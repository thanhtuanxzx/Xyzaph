# 🌌 Xyzaph (Ex-Zai-Zaph)

**Xyzaph** là giải pháp lưu trữ và chia sẻ tệp tin tạm thời tối giản, bảo mật và có khả năng tự phục hồi mạnh mẽ. Dự án được thiết kế để chạy song song trên hai nền tảng (Hugging Face Spaces) nhằm đảm bảo dữ liệu luôn được an toàn thông qua cơ chế đồng bộ hóa kép độc bản.

---

## 🏗️ Kiến trúc hệ thống

Xyzaph bao gồm hai thành phần cốt lõi hoạt động độc lập nhưng gắn kết chặt chẽ:

1.  **Xyzaph Front (`up-load`)**: Giao diện người dùng chính. Hỗ trợ upload file ẩn danh, đặt mật khẩu, tùy chỉnh slug và xem trước (preview) tệp tin trực tiếp.
2.  **Xyzaph Vault (`backup`)**: Kho lưu trữ "vọng" (Echo Vault). Nó đóng vai trò như một server lưu trữ dự phòng, chỉ chấp nhận kết nối an toàn từ server chính để lưu trữ bản sao dữ liệu.

## ✨ Tính năng nổi bật

-   🚀 **Tốc độ cực cao**: Xây dựng trên nền tảng FastAPI.
-   🔒 **Bảo mật kép**: Hỗ trợ mật khẩu truy cập cho từng file và Token bảo mật giữa các server.
-   ⏳ **Tự động dọn dẹp**: Thiết lập thời gian hết hạn cho file (1h, 1 ngày, 7 ngày... hoặc vĩnh viễn).
-   🔄 **Đồng bộ tự chuyển**: Tự động sao lưu sang Vault mỗi 12 giờ.
-   ⚙️ **Admin Control**: API quản trị mạnh mẽ để kiểm tra danh sách file, kích hoạt Backup hoặc Restore ngay lập tức.
-   🎨 **Giao diện Doto**: Thiết kế tối giản, hiện đại và thân thiện.

## 🚀 Hướng dẫn cài đặt & Triển khai

### 1. Chuẩn bị biến môi trường (Secrets)
Cài đặt các biến sau trên Hugging Face Spaces hoặc trong file `.env`:

| Biến | Ý nghĩa |
| :--- | :--- |
| `BACKUP_SECRET_TOKEN` | Mã bí mật dùng chung giữa 2 server |
| `BACKUP_SERVER_URL` | URL của Space Vault (Vault) |
| `ADMIN_PASSWORD` | Mật khẩu truy cập các lệnh Admin |

### 2. Triển khai
- **Space chính**: Trỏ vào thư mục `/up-load`
- **Space dự phòng**: Trỏ vào thư mục `/backup`

## 🛠️ Quản trị nhanh (API)

- **Xem danh sách file**: `GET /admin/files?password=YOUR_PASS`
- **Đồng bộ thủ công**: `POST /admin/sync` (với field `password`)
- **Khôi phục dữ liệu**: `POST /admin/restore` (với field `password`)

---

## 📜 Giấy phép (License)

Dự án này được phát hành dưới giấy phép **MIT License**. Bạn có quyền tự do sử dụng, chỉnh sửa và phân phối lại.

---
*Made with ❤️ by Thanh Tuan*
