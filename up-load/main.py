import os
import shutil
import time
import glob
import asyncio
import mimetypes
import pathlib
import re
import json
import hashlib
from datetime import datetime, timedelta

from fastapi import FastAPI, UploadFile, File, Form, Request, HTTPException, Query
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.middleware.cors import CORSMiddleware
import httpx


# CONFIG
API_VERSION = "1.0"
TMP_DIR = os.environ.get("TMP_DIR", "/tmp")  # container /tmp by default
# 30GB max file size
MAX_BYTES = 30 * 1024 * 1024 * 1024
CLEANUP_INTERVAL_SECONDS = 600  # run cleanup every 10 minutes
# 7 days expiry
EXPIRE_SECONDS = 7 * 24 * 3600
CHUNK_SIZE = 1024 * 1024  # 1MB chunks

# Blacklist of extensions (lowercase, without dot)
DISALLOWED_EXT = {
  
}

# BACKUP CONFIG
BACKUP_SERVER_URL = os.environ.get("BACKUP_SERVER_URL") # e.g. https://user-backup.hf.space
BACKUP_SECRET_TOKEN = os.environ.get("BACKUP_SECRET_TOKEN")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")
SYNC_INTERVAL_SECONDS = 12 * 3600 # 12 hours

# ensure tmp dir exists
os.makedirs(TMP_DIR, exist_ok=True)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)  # restrict /docs

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, specify your frontend domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

templates = Jinja2Templates(directory="templates")
app.mount("/static", StaticFiles(directory="static"), name="static")


def sanitize_slug(s: str) -> str:
    s = re.sub(r"[^\w\-\.]", "", s)  # allow letters, numbers, underscore, hyphen, dot
    return s[:128]


def file_exists_for_slug(slug: str):
    pattern = os.path.join(TMP_DIR, f"{slug}.*")
    matches = glob.glob(pattern)
    return matches[0] if matches else None


def make_file_path(slug: str, filename: str):
    _, ext = os.path.splitext(filename)
    ext = ext.lower()
    return os.path.join(TMP_DIR, f"{slug}{ext}")


def make_meta_path(slug: str):
    return os.path.join(TMP_DIR, f"{slug}.meta.json")


def hash_password(password: str) -> str:
    """Hash password using SHA256"""
    return hashlib.sha256(password.encode()).hexdigest()


def load_metadata(slug: str) -> dict:
    """Load metadata for a file"""
    meta_path = make_meta_path(slug)
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_metadata(slug: str, metadata: dict):
    """Save metadata for a file"""
    meta_path = make_meta_path(slug)
    try:
        with open(meta_path, "w") as f:
            json.dump(metadata, f)
    except Exception:
        pass


def gen_slug(length=8):
    import secrets, string
    alphabet = string.ascii_lowercase + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))


async def save_upload_to_tmp(upload_file: UploadFile, dest_path: str):
    total = 0
    # write in chunks
    with open(dest_path, "wb") as f:
        while True:
            chunk = await upload_file.read(CHUNK_SIZE)
            if not chunk:
                break
            f.write(chunk)
            total += len(chunk)
            if total > MAX_BYTES:
                # cleanup partial file
                f.close()
                try:
                    os.remove(dest_path)
                except Exception:
                    pass
                raise HTTPException(status_code=413, detail="File exceeds max size (2GB).")
    return total


@app.on_event("startup")
async def startup_event():
    # launch cleanup background task
    loop = asyncio.get_event_loop()
    loop.create_task(cleaner_task())
    if BACKUP_SERVER_URL and BACKUP_SECRET_TOKEN:
        loop.create_task(periodic_sync_task())


async def cleaner_task():
    """
    Periodically remove files older than their expiration time.
    If metadata is missing or invalid, falls back to EXPIRE_SECONDS.
    """
    while True:
        try:
            now = time.time()
            for path in glob.glob(os.path.join(TMP_DIR, "*")):
                try:
                    # Skip metadata files and directories
                    if not os.path.isfile(path) or path.endswith(".meta.json"):
                        continue
                    
                    # Try to find slug from filename
                    slug = os.path.splitext(os.path.basename(path))[0]
                    metadata = load_metadata(slug)
                    
                    if metadata and "expires_at" in metadata:
                        expires_at_str = metadata["expires_at"]
                        if expires_at_str is None:
                            # Infinite expiration
                            continue
                        
                        expires_at = datetime.fromisoformat(expires_at_str)
                        if datetime.utcnow() > expires_at:
                            os.remove(path)
                            meta_path = make_meta_path(slug)
                            if os.path.exists(meta_path):
                                try:
                                    os.remove(meta_path)
                                except Exception:
                                    pass
                    else:
                        # Fallback for files without metadata or old logic
                        mtime = os.path.getmtime(path)
                        if now - mtime > EXPIRE_SECONDS:
                            os.remove(path)
                            # Cleanup meta if it exists even if load_metadata failed
                            meta_path = make_meta_path(slug)
                            if os.path.exists(meta_path):
                                try:
                                    os.remove(meta_path)
                                except Exception:
                                    pass
                except Exception:
                    continue
        except Exception:
            pass
        await asyncio.sleep(CLEANUP_INTERVAL_SECONDS)


async def perform_sync():
    """Logic to sync files to backup server"""
    if not BACKUP_SERVER_URL or not BACKUP_SECRET_TOKEN:
        return {"status": "error", "message": "Backup config missing"}
    
    headers = {"Authorization": f"Bearer {BACKUP_SECRET_TOKEN}"}
    synced_count = 0
    errors = []
    
    # 1. Get list of files on backup server
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(f"{BACKUP_SERVER_URL}/api/backup/list", headers=headers)
            if resp.status_code != 200:
                return {"status": "error", "message": f"Failed to list backup: {resp.text}"}
            backup_files = {item["slug"] for item in resp.json()}
    except Exception as e:
        return {"status": "error", "message": str(e)}

    # 2. Find local files that are NOT in backup
    for path in glob.glob(os.path.join(TMP_DIR, "*")):
        if not os.path.isfile(path) or path.endswith(".meta.json"):
            continue
        
        slug = os.path.splitext(os.path.basename(path))[0]
        if slug in backup_files:
            continue
            
        # 3. Push to backup
        metadata = load_metadata(slug)
        if not metadata:
            continue # skip if no metadata
        
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                with open(path, "rb") as f:
                    files = {"file": (metadata.get("filename"), f)}
                    data = {"metadata_json": json.dumps({**metadata, "slug": slug})}
                    resp = await client.post(
                        f"{BACKUP_SERVER_URL}/api/backup/push",
                        headers=headers,
                        files=files,
                        data=data
                    )
                    if resp.status_code == 200:
                        synced_count += 1
                    else:
                        errors.append(f"Failed {slug}: {resp.text}")
        except Exception as e:
            errors.append(f"Error {slug}: {str(e)}")
            
    return {"status": "done", "synced": synced_count, "errors": errors}


async def periodic_sync_task():
    """Runs sync every 12 hours"""
    while True:
        await asyncio.sleep(SYNC_INTERVAL_SECONDS)
        try:
            await perform_sync()
        except Exception:
            pass


@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {
        "request": request,
        "api_version": API_VERSION,
        "max_bytes": MAX_BYTES,
        "expire_seconds": EXPIRE_SECONDS
    })


@app.post("/api/upload")
async def api_upload(
    file: UploadFile = File(...),
    password: str = Form(None),
    custom_slug: str = Form(None),
    expire: int = Form(None)  # seconds, 0 = never
):
    filename = file.filename or "upload"
    _, ext = os.path.splitext(filename)
    ext_l = ext.lower().lstrip(".")
    if ext_l in DISALLOWED_EXT:
        raise HTTPException(status_code=400, detail=f"Disallowed file type: {ext}")

    # Validate password if provided
    if password:
        password = password.strip()
        if len(password) < 4:
            raise HTTPException(status_code=400, detail="Password must be at least 4 characters long.")

    # choose slug
    if custom_slug:
        slug = sanitize_slug(custom_slug)
        if not slug:
            raise HTTPException(status_code=400, detail="Invalid custom slug.")
        if file_exists_for_slug(slug):
            raise HTTPException(status_code=409, detail="Slug already exists.")
    else:
        # generate until free
        for _ in range(8):
            slug = gen_slug(8)
            if not file_exists_for_slug(slug):
                break
        else:
            # fallback long slug
            slug = gen_slug(16)

    dest = make_file_path(slug, filename)

    # save file (enforces max size)
    try:
        bytes_written = await save_upload_to_tmp(file, dest)
    except HTTPException as e:
        raise e
    except Exception as e:
        # cleanup if any partial file
        try:
            if os.path.exists(dest):
                os.remove(dest)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="Failed to save file.")

    # Save metadata (password hash if provided)
    if expire is not None:
        if expire <= 0:
            expires_at = None
        else:
            expires_at = datetime.utcnow() + timedelta(seconds=expire)
    else:
        expires_at = datetime.utcnow() + timedelta(seconds=EXPIRE_SECONDS)

    metadata = {
        "filename": filename,
        "size": bytes_written,
        "created_at": datetime.utcnow().isoformat(),
        "expires_at": expires_at.isoformat() if expires_at else None,
        "password_hash": hash_password(password) if password else None,
    }
    save_metadata(slug, metadata)

    url = f"/f/{slug}"
    return JSONResponse({
        "slug": slug,
        "url": url,
        "filename": filename,
        "size": bytes_written,
        "expires_at": int(expires_at.timestamp()) if expires_at else None
    })


@app.get("/f/{slug}")
async def serve_file(
    slug: str,
    dl: int = 0,
    password: str = Query(None)
):
    # find file by slug
    path = file_exists_for_slug(slug)
    if not path:
        raise HTTPException(status_code=404, detail="File not found or expired.")

    # Check password if file is password protected
    metadata = load_metadata(slug)
    if metadata.get("password_hash"):
        if not password:
            raise HTTPException(
                status_code=401,
                detail="Password required. Please provide password parameter."
            )
        # Verify password
        provided_hash = hash_password(password)
        if provided_hash != metadata["password_hash"]:
            raise HTTPException(
                status_code=403,
                detail="Incorrect password."
            )

    # serve with correct media_type
    mime_type, _ = mimetypes.guess_type(path)
    filename = metadata.get("filename") or os.path.basename(path)
    
    if dl:
        # force download
        return FileResponse(
            path,
            media_type=mime_type or "application/octet-stream",
            filename=filename
        )
    
    # decide inline vs attachment by mime
    inline_media = {"image", "video", "audio", "text", "application/pdf"}
    mt = mime_type or ""
    if any(mt.startswith(p) for p in inline_media) or mt == "application/pdf":
        return FileResponse(
            path,
            media_type=mime_type or "application/octet-stream",
            filename=filename
        )
    else:
        return FileResponse(
            path,
            media_type=mime_type or "application/octet-stream",
            filename=filename
        )


@app.get("/api/info")
async def api_info():
    curl_example = (
        "curl -X POST -H \"Accept: application/json\" "
        "-F \"file=@/path/to/file\" "
        "https://thanhtuanxzx.hf.space/f --output -"
    )
    return {
        "version": API_VERSION,
        "upload_endpoint": "/api/upload",
        "file_endpoint_example": "/f/<slug>",
        "max_size_bytes": MAX_BYTES,
        "expiry_seconds": EXPIRE_SECONDS,
        "curl_example": curl_example,
        "backup_enabled": bool(BACKUP_SERVER_URL and BACKUP_SECRET_TOKEN)
    }

@app.post("/admin/sync")
async def admin_sync(password: str = Form(...)):
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid admin password")
    
    result = await perform_sync()
    return result

@app.post("/admin/restore")
async def admin_restore(password: str = Form(...)):
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid admin password")
    
    if not BACKUP_SERVER_URL or not BACKUP_SECRET_TOKEN:
        return {"status": "error", "message": "Backup config missing"}
        
    headers = {"Authorization": f"Bearer {BACKUP_SECRET_TOKEN}"}
    restored_count = 0
    errors = []
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(f"{BACKUP_SERVER_URL}/api/backup/list", headers=headers)
            if resp.status_code != 200:
                return {"status": "error", "message": "Failed to list backup"}
            backup_list = resp.json()
    except Exception as e:
        return {"status": "error", "message": str(e)}

    for item in backup_list:
        slug = item["slug"]
        if file_exists_for_slug(slug):
            continue
            
        # Download file
        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                # Get metadata
                m_resp = await client.get(f"{BACKUP_SERVER_URL}/api/backup/meta/{slug}", headers=headers)
                if m_resp.status_code != 200:
                    errors.append(f"Failed meta {slug}")
                    continue
                metadata = m_resp.json()
                
                # Get file
                f_resp = await client.get(f"{BACKUP_SERVER_URL}/api/backup/pull/{slug}", headers=headers)
                if f_resp.status_code == 200:
                    dest = make_file_path(slug, metadata.get("filename", "restored"))
                    with open(dest, "wb") as f:
                        f.write(f_resp.content)
                    save_metadata(slug, metadata)
                    restored_count += 1
                else:
                    errors.append(f"Failed pull {slug}")
        except Exception as e:
            errors.append(f"Error {slug}: {str(e)}")
            
    return {"status": "done", "restored": restored_count, "errors": errors}


@app.get("/admin/files")
async def admin_list_files(password: str = Query(...)):
    if password != ADMIN_PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid admin password")
    
    results = []
    for meta_file in glob.glob(os.path.join(TMP_DIR, "*.meta.json")):
        try:
            with open(meta_file, "r") as f:
                meta = json.load(f)
                slug = os.path.basename(meta_file).replace(".meta.json", "")
                results.append({
                    "slug": slug,
                    "filename": meta.get("filename"),
                    "size": meta.get("size"),
                    "created_at": meta.get("created_at"),
                    "expires_at": meta.get("expires_at"),
                    "protected": bool(meta.get("password_hash"))
                })
        except Exception:
            continue
    return results
