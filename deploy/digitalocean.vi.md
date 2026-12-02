# Triển khai job đồng bộ hằng ngày lên DigitalOcean

[English guide](digitalocean.md)

DigitalOcean App Platform lấy code từ nhánh `master`, build bằng Dockerfile
hiện tại và chạy job đồng bộ lúc **03:17 sáng mỗi ngày theo giờ Việt Nam**.
GitHub Actions tiếp tục build và chạy test. Các bước bên dưới dùng
[cấu hình App Platform](digitalocean.app.yaml) của repo.

## 1. Tạo Spaces bucket để lưu log

1. Trong DigitalOcean, mở **Spaces Object Storage → Create Bucket**.
   Chọn **Standard Storage** và **Singapore (SGP1)**. Giữ **File Listing**
   ở chế độ **Restricted** và dùng URL gốc của bucket với CDN tắt.
2. Trong **Access Keys**, tạo key loại **Limited Access** cho bucket vừa tạo,
   cấp quyền **Read/Write/Delete** với các tệp trong bucket. Lưu lại access key
   ID và secret.
3. Ghi lại tên bucket và mã vùng `sgp1` để điền vào cấu hình job.

[Tạo Spaces bucket](https://docs.digitalocean.com/products/spaces/getting-started/quickstart/)
· [Quản lý Spaces access key](https://docs.digitalocean.com/products/spaces/how-to/manage-access/)

## 2. Tạo Scheduled Job và chạy thử

1. Đưa bản thay đổi lên nhánh `master` và kiểm tra CI đã pass.
2. Mở **App Platform → Create App**. Kết nối GitHub, chọn repo
   `luudatphat/chat-bot`, nhánh `master` và thư mục gốc của repo.
   Chọn vùng **Singapore**, loại tài nguyên **Job** và trigger **On a schedule**.
   Dùng `Dockerfile` ở thư mục gốc, chọn một instance và để **Autodeploy** tắt
   trong lúc thiết lập.
3. Điền lệnh dưới đây vào **Run Command**. Nếu muốn thử trong ngày, chọn tạm
   một giờ còn đủ thời gian để deploy xong. Cron sẽ lặp lại hằng ngày ở mốc
   đó cho tới khi bạn chuyển sang lịch chính.

   ```sh
   python -m deploy.digitalocean_job --dry-run
   ```

4. Thêm các biến môi trường vào job với phạm vi **Run time**. Dùng lại API key
   và Vector Store ID của dự án OpenAI hiện tại.

   | Biến môi trường | Điền giá trị nào | Bật **Encrypt** |
   |---|---|---|
   | `OPENAI_API_KEY` | API key của dự án OpenAI | Có |
   | `VECTOR_STORE_ID` | ID `vs_...` của Vector Store đang dùng | Có |
   | `SPACES_BUCKET` | Tên bucket vừa tạo | Không |
   | `SPACES_REGION` | `sgp1` nếu chọn Singapore | Không |
   | `SPACES_ACCESS_KEY_ID` | Access key ID của Spaces | Có |
   | `SPACES_SECRET_ACCESS_KEY` | Secret của Spaces access key | Có |

5. Deploy. Sau giờ thử, vào **Activity → Jobs** để kiểm tra job đã tự chạy và
   hoàn tất thành công. Mở URL dưới đây bằng cửa sổ ẩn danh, thay `<bucket>`
   và `<region>` bằng thông tin thật. Kiểm tra thời gian chạy, `mode`,
   `status` và số liệu có khớp với lượt thử.

   ```text
   https://<bucket>.<region>.digitaloceanspaces.com/latest-dry-run.log
   ```

[Tạo app trên App Platform](https://docs.digitalocean.com/products/app-platform/how-to/create-apps/)
· [Cấu hình Scheduled Job](https://docs.digitalocean.com/products/app-platform/how-to/manage-jobs/)

## 3. Bật đồng bộ hằng ngày và kiểm tra link log

1. Sau khi dry-run thành công, đổi **Run Command** thành
   `python -m deploy.digitalocean_job`. Đặt lịch **03:17 sáng giờ Việt Nam**
   theo cấu hình sau.

   ```yaml
   schedule:
     cron: "17 3 * * *"
     time_zone: Asia/Ho_Chi_Minh
   ```

2. Sau lượt chạy thật đầu tiên, kiểm tra kết quả trong **Activity → Jobs**.
   Mở URL dưới đây bằng cửa sổ ẩn danh và xác nhận log có `"mode": "sync"`,
   thời gian mới nhất và số liệu của lượt vừa chạy. Sau đó thêm URL với
   tên bucket và vùng thật vào mục **Link to daily job logs** trong README.

   ```text
   https://<bucket>.<region>.digitaloceanspaces.com/latest.log
   ```

Mỗi lượt chạy lưu một bản tóm tắt riêng tư dưới `runs/` và cập nhật link công
khai tương ứng với chế độ chạy. Log công khai gồm thời gian, trạng thái và số
liệu. Chi tiết lỗi nằm ở **Activity → Jobs**. Nếu tải log lên Spaces thất bại
hoặc job dừng trước khi kịp tải, URL công khai có thể vẫn hiển thị lượt trước.
Hãy đối chiếu thời gian trong log với lịch chạy dự kiến.

## 4. Bật tự động triển khai (CD)

Đặt GitHub CI làm điều kiện bắt buộc trước khi merge vào `master`, rồi bật
**Autodeploy** cho source của job trên DigitalOcean. App Platform sẽ build
lại sau khi merge và job theo lịch sẽ dùng bản triển khai đang hoạt động.
Chỉ duy trì một lịch tự động ghi vào Vector Store trên DigitalOcean. Nếu cần
tạm dừng cập nhật Vector Store, thêm lại `--dry-run` vào **Run Command**.

[Quản lý bản triển khai trên App Platform](https://docs.digitalocean.com/products/app-platform/how-to/manage-deployments/)
