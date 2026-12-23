# Đưa FinCo lên AWS

Làm lần lượt từ trên xuống. Lệnh dùng cho PowerShell, chạy ở thư mục gốc của repo. Chi phí khi chạy liên tục khoảng 110 USD/tháng, chưa tính Groq (xem mục 10 của [plan](../PLAN_NANG_CAP.md)); mục 6 chỉ cách tắt khi không dùng.

## 1. Tài khoản (chỉ bạn làm được)

1. **AWS**: đăng nhập root, bật MFA. Vào IAM tạo một người dùng quản trị riêng (quyền `AdministratorAccess`), bật MFA cho người dùng đó, rồi thôi dùng root.
2. **Groq**: nâng tổ chức lên Developer Tier. Gói miễn phí giới hạn 8.000 token/phút, trong khi một lượt thẩm định dùng khoảng 28.000 token. Đặt giới hạn chi tiêu, và bật Zero Data Retention trong Data Controls.
3. **Repo**: remote hiện tại thuộc tài khoản `DATOXIC`. Nên tạo repo riêng tư của bạn rồi đẩy nhánh `nang-cap-web` sang đó. CI chạy ngay khi push.

## 2. Công cụ trên máy

```powershell
winget install --exact --id Amazon.AWSCLI
```

```powershell
winget install --exact --id Hashicorp.Terraform
```

Mở terminal mới, rồi đăng nhập AWS qua trình duyệt. Cách này không tạo khóa truy cập dài hạn trên máy:

```powershell
aws login --profile finco-login
```

Chọn vùng `ap-southeast-1`. Sau đó thêm đoạn dưới vào file `~\.aws\config` để Terraform và script dùng chung phiên đăng nhập này:

```ini
[profile finco]
region = ap-southeast-1
credential_process = aws configure export-credentials --profile finco-login --format process
```

Mỗi lần mở terminal để làm việc với AWS:

```powershell
$env:AWS_PROFILE = "finco"
```

Kiểm tra đúng tài khoản:

```powershell
aws sts get-caller-identity
```

## 3. Tạo hạ tầng

```powershell
Copy-Item infra/terraform.example.tfvars infra/terraform.tfvars
```

Sửa email trong `infra/terraform.tfvars`, rồi:

```powershell
terraform -chdir=infra init
```

Tạo cảnh báo chi phí **trước** mọi thứ khác (mốc 20, 50 và 100 USD):

```powershell
terraform -chdir=infra apply -target="aws_budgets_budget.monthly"
```

Tạo phần còn lại, mất khoảng 10–15 phút. Đọc danh sách trước khi gõ `yes`:

```powershell
terraform -chdir=infra apply
```

AWS gửi một email xác nhận nhận cảnh báo; bấm link trong đó. Nếu báo lỗi về thời gian sao lưu của gói miễn phí, đặt `db_backup_days = 1`.

File `infra/terraform.tfstate` chứa thông tin nhạy cảm và là thứ duy nhất nối Terraform với hạ tầng. Không commit, không xóa, và giữ một bản sao an toàn.

## 4. Khóa Groq

Mở Parameter Store trên AWS Console (đúng vùng Singapore), tạo tham số:

- Name: `/finco/prod/GROQ_API_KEY`
- Type: `SecureString`
- Value: khóa Groq

Nhập trên Console để khóa không nằm trong lịch sử dòng lệnh.

## 5. Triển khai

Script chỉ đưa lên những gì đã commit.

```powershell
.venv-web/Scripts/python.exe scripts/aws.py deploy
```

Lần đầu mất 10–20 phút vì phải đóng gói mô hình bge-m3. Lệnh in ra địa chỉ web khi xong. Tạo tài khoản đăng nhập (mật khẩu tạm được gửi qua email):

```powershell
.venv-web/Scripts/python.exe scripts/aws.py add-user email-cua-ban@example.com
```

Kiểm tra trên điện thoại dùng 4G:

- [ ] `APP-014` ra **Duyệt**, `APP-015` ra **Từ chối**.
- [ ] Hỏi về vay mua ô tô: AI trả lời là không có quy định.
- [ ] Hai người chạy hai hồ sơ cùng lúc, kết quả không lẫn nhau.
- [ ] Khởi động lại EC2 trong Console khi đang chạy: lượt đó tự chạy tiếp, sau khoảng 2 phút kể từ khi máy lên.

## 6. Vận hành

| Việc | Lệnh |
|---|---|
| Tắt để tiết kiệm | `.venv-web/Scripts/python.exe scripts/aws.py stop` |
| Bật lại | `.venv-web/Scripts/python.exe scripts/aws.py start` |
| Quay về bản cũ | `.venv-web/Scripts/python.exe scripts/aws.py deploy --tag <commit>` (3 image gần nhất) |
| Xem log | CloudWatch, nhóm `/finco/app` |
| Vào máy chủ | EC2 Console, chọn máy, Connect, Session Manager |
| Đổi khóa Groq | Sửa tham số ở mục 4, rồi `deploy` lại |

Khi tắt, ổ đĩa và IP tĩnh vẫn tính tiền. AWS tự bật lại RDS sau 7 ngày.

Xóa toàn bộ, **kể cả dữ liệu, không khôi phục được**:

```powershell
terraform -chdir=infra destroy
```

Sau đó xóa riêng tham số khóa Groq trong Parameter Store.

## Chạy thử ở máy cá nhân

Cần `.venv` của đồ án và môi trường nhẹ cho phần web:

```powershell
py -3.13 -m venv .venv-web
```

```powershell
.venv-web/Scripts/python.exe -m pip install -r requirements-web-dev.txt
```

```powershell
.venv-web/Scripts/python.exe scripts/dev_web.py
```

Ở terminal thứ hai:

```powershell
npm --prefix web ci
```

```powershell
npm --prefix web run dev
```

Mở http://localhost:5173. LLM lấy từ `.env`. Muốn thử giao diện mà không gọi LLM thật, chạy `scripts/fake_llm.py` và đặt `GROQ_BASE_URL=http://127.0.0.1:8200/v1`.
