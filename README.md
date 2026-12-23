# DocCraft — Quét Ảnh, PDF & Chỉnh Sửa Đúng Mẫu Chữ

Ứng dụng quét ảnh chụp/scan và file PDF, tự động nhận diện phông chữ, kích thước, màu mực, màu nền và cho phép chỉnh sửa nội dung trực tiếp khớp đúng mẫu chữ gốc.

## Tính năng chính
- **Trích xuất chuẩn từ PDF điện tử** (PyMuPDF): đọc trực tiếp font, cỡ chữ, màu sắc, in đậm/in nghiêng, tọa độ từng khối chữ.
- **Quét OCR Tiếng Việt + Tiếng Anh** (Tesseract OCR) kết hợp thị giác máy tính (OpenCV) tự động khớp mẫu chữ cho ảnh PNG/JPG/WebP và PDF scan.
- **Xử lý ảnh bị nghiêng**: Tự động căn thẳng trang (Auto-Deskew), xoay trang 90°/góc tùy chỉnh, và xoay góc từng khối chữ riêng lẻ (`-45°` đến `+45°`).
- **Xóa nền thông minh** (OpenCV Telea Inpainting) & xuất file **PNG / PDF** sắc nét.

## Tải file `DocCraft.exe` (Windows)
Vào tab **Actions** → chọn lần chạy mới nhất của **Build Windows DocCraft.exe** → tải artifact **`DocCraft-Windows-EXE`** để lấy 1 file `DocCraft.exe` chạy độc lập (đã nhúng sẵn Tesseract OCR tiếng Việt).
