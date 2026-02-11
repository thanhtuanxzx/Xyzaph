import os
import json
import time
import glob
import shutil
from datetime import datetime
from typing import List, Optional

from fastapi import FastAPI, UploadFile, File, Form, Header, HTTPException, Request
from fastapi.responses import JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware

# CONFIG
API_VERSION = "1.0"
TMP_DIR = os.environ.get("TMP_DIR", "/tmp")
BACKUP_SECRET_TOKEN = os.environ.get("BACKUP_SECRET_TOKEN", "default_secret_token_change_me")

os.makedirs(TMP_DIR, exist_ok=True)

app = FastAPI(title="thanhtuanxzx Backup Vault", docs_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def verify_token(authorization: Optional[str] = Header(None)):
    if not authorization or authorization != f"Bearer {BACKUP_SECRET_TOKEN}":
        raise HTTPException(status_code=401, detail="Invalid or missing backup token.")

def make_meta_path(slug: str):
    return os.path.join(TMP_DIR, f"{slug}.meta.json")

def load_metadata(slug: str) -> dict:
    meta_path = make_meta_path(slug)
    if os.path.exists(meta_path):
        try:
            with open(meta_path, "r") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}

@app.get("/")
async def root():
    return {"status": "online", "service": "thanhtuanxzx Backup Vault"}

@app.post("/api/backup/push")
async def backup_push(
    file: UploadFile = File(...),
    metadata_json: str = Form(...),
    authorization: str = Header(None)
):
    verify_token(authorization)
    
    try:
        meta = json.loads(metadata_json)
        slug = meta.get("slug")
        if not slug:
            raise HTTPException(status_code=400, detail="Missing slug in metadata.")
        
        filename = meta.get("filename", "upload")
        _, ext = os.path.splitext(filename)
        dest_path = os.path.join(TMP_DIR, f"{slug}{ext.lower()}")
        
        # Save file
        with open(dest_path, "wb") as f:
            shutil.copyfileobj(file.file, f)
            
        # Save metadata
        meta_path = make_meta_path(slug)
        with open(meta_path, "w") as f:
            json.dump(meta, f)
            
        return {"status": "success", "slug": slug}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Backup failed: {str(e)}")

@app.get("/api/backup/list")
async def backup_list(authorization: str = Header(None)):
    verify_token(authorization)
    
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
                    "expires_at": meta.get("expires_at")
                })
        except Exception:
            continue
    return results

@app.get("/api/backup/pull/{slug}")
async def backup_pull(slug: str, authorization: str = Header(None)):
    verify_token(authorization)
    
    # Find file path (slug.* but not .meta.json)
    pattern = os.path.join(TMP_DIR, f"{slug}.*")
    matches = [f for f in glob.glob(pattern) if not f.endswith(".meta.json")]
    
    if not matches:
        raise HTTPException(status_code=404, detail="Backup file not found.")
    
    path = matches[0]
    metadata = load_metadata(slug)
    
    return FileResponse(
        path,
        filename=metadata.get("filename") or os.path.basename(path),
        media_type="application/octet-stream"
    )

@app.get("/api/backup/meta/{slug}")
async def backup_meta(slug: str, authorization: str = Header(None)):
    verify_token(authorization)
    meta = load_metadata(slug)
    if not meta:
        raise HTTPException(status_code=404, detail="Metadata not found.")
    return meta
