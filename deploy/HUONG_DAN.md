# Đưa FinCo lên AWS

Làm lần lượt từ trên xuống. Lệnh dùng cho PowerShell, chạy ở thư mục gốc của repo.

> **Trạng thái ngày 24/12/2026.** Mục 1–4 đã xong (còn bật MFA). Mục 5 đã đo nhưng **chưa đạt** (kết quả ở mục 5 của plan), nên chưa tạo máy chủ nào. Đừng sang mục 6 khi mục 5 chưa đạt.

| Giai đoạn | Mục | Chi phí |
|---|---|---|
| Chuẩn bị và gọi thử mô hình | 1–4 | dưới 0,01 USD |
| Đo chất lượng trên máy cá nhân | 5 | dưới 2 USD |
| Đưa lên Internet | 6–7 | ước tính ~110 USD/tháng nếu bật 24/7, tức 120 USD credit hết trong khoảng một tháng; ~15 USD nếu chỉ bật khi demo |

## 1. Tài khoản

Viết cho tài khoản kiểu mới của AWS: đăng nhập bằng Builder ID, tài nguyên nằm trong **project**, quản lý ở [AWS Settings](https://settings.aws.com). Kiểu này không có tài khoản root và không cần tạo người dùng IAM để quản trị.

1. **Vùng**: vào AWS Settings, Project, Additional Info, xem Region. Bản này viết cho Mumbai (`ap-south-1`). AWS gán cố định vùng này và chỉ cho tạo tài nguyên ở đó. Nếu thấy vùng khác, thay `ap-south-1` ở mọi chỗ trong hướng dẫn và đặt `region`, `llm_region` trong `infra/terraform.tfvars`.
2. **MFA**: mỗi người tự bật trong AWS Settings.
3. **Làm chung**: chủ project mời người kia ở Manage team. Cả hai đều có quyền quản trị tài nguyên; chỉ chủ project xem được credit, thêm phương thức thanh toán và nâng gói. **Chỉ một người chạy Terraform**, vì trạng thái hạ tầng nằm trong file trên máy người đó.
4. **Gói miễn phí**: không bị trừ tiền thật. Nhưng khi hết credit hoặc hết 6 tháng, tài khoản tự đóng và mất quyền truy cập dữ liệu; có 90 ngày để nâng gói lấy lại. Nâng lên gói trả phí thì không quay lại được.
5. **Repo**: nên có repo riêng tư chung rồi đẩy nhánh `nang-cap-web` sang đó. CI chạy ngay khi push.

Không cần tài khoản Groq hay OpenAI.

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

Trong trình duyệt, chọn đúng project. Khi được hỏi vùng, nhập `ap-south-1`. Phiên quá khoảng 12 giờ thì lệnh `deploy` bị máy chủ từ chối (`AccessDenied`) dù các lệnh khác vẫn chạy; đăng nhập lại là hết. Sau đó thêm đoạn dưới vào file `~\.aws\config` để Terraform và script dùng chung phiên đăng nhập này:

```ini
[profile finco]
region = ap-south-1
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

## 3. Cảnh báo chi phí

Làm **trước** khi gọi mô hình hay tạo tài nguyên. Tạo file cấu hình:

```powershell
Copy-Item infra/terraform.example.tfvars infra/terraform.tfvars
```

Sửa email trong `infra/terraform.tfvars`, rồi:

```powershell
terraform -chdir=infra init
```

Tạo cảnh báo ở mốc 20, 50 và 100 USD:

```powershell
terraform -chdir=infra apply -target="aws_budgets_budget.monthly"
```

Cảnh báo tính theo tiền trước khi trừ credit, nên cũng là cách biết credit còn bao nhiêu. Nó chỉ gửi email, **không tự tắt máy**, và số liệu có thể trễ vài giờ.

## 4. Gọi thử mô hình

`gpt-oss-120b` có sẵn, không cần đăng ký hay phương thức thanh toán. Gọi thử nghĩa là bạn chấp nhận [điều khoản sử dụng](https://aws.amazon.com/legal/bedrock/third-party-models/) của mô hình:

```powershell
aws bedrock-runtime converse --region ap-south-1 --model-id openai.gpt-oss-120b-1:0 --messages "role=user,content=[{text=Chao ban}]" --query "output.message.content"
```

Có câu trả lời là được. Nếu báo hết phiên đăng nhập, chạy lại `aws login --profile finco-login`.

GPT-5.6 Luna và GPT-6 Luna không gọi được trên tài khoản này (24/12/2026). Muốn dùng phải nhờ [AWS Sales](https://aws.amazon.com/contact-us/sales-support/) mở, và credit có thể không áp dụng cho chúng.

## 5. Đo chất lượng trên máy cá nhân

Cài thêm thư viện AWS vào môi trường đánh giá (chỉ làm một lần):

```powershell
.venv/Scripts/python.exe -m pip install "openai[bedrock]==3.26.1"
```

Trong `.env`, xóa dòng `LLM_MODEL` cũ rồi thêm:

```ini
LLM_PROVIDER=bedrock
LLM_API=chat
LLM_MODEL=openai.gpt-oss-120b-1:0
LLM_TIMEOUT=120
FINCO_CRITIC=0
```

Không có khóa nào ở đây: chương trình dùng phiên `aws login`, nên nhớ đặt `$env:AWS_PROFILE` như ở mục 2. `FINCO_CRITIC=0` để so được với số đo gốc 34/37. Các dòng `GROQ_*` cũ có thể để nguyên, chúng bị bỏ qua.

Thử trước vài ca, tốn khoảng 0,05 USD:

```powershell
.venv/Scripts/python.exe run.py eval --ids APP-014 APP-015 APP-018 N03
```

Ổn thì chạy đủ 37 ca:

```powershell
.venv/Scripts/python.exe run.py eval --apps --out-dir eval/out/lan-1
```

Chạy lần hai với `--out-dir eval/out/lan-2`. Bị dừng giữa chừng vì hạn mức thì chạy tiếp bằng `--resume` và file log mà chương trình in ra.

Chỉ đi tiếp khi đạt điều kiện ở mục 5 của plan: đúng 21/21 hồ sơ ở cả hai lần, trung bình từ 34/37 ca, thẩm định p95 dưới 120 giây. Lần đo ngày 24/12/2026 đạt 21/21 và p95 28 giây, nhưng mới được 33/37 ca; mức này được chấp nhận cho bản demo dùng dữ liệu giả.

Nếu đổi mô hình, ghi `llm_model` vào `infra/terraform.tfvars` trước khi sang mục 6. Mặc định của Terraform hiện là `openai.gpt-oss-120b-1:0`.

## 6. Tạo hạ tầng và triển khai

Từ bước này bắt đầu tính tiền theo giờ. Đọc danh sách trước khi gõ `yes`; việc tạo mất khoảng 10–15 phút:

```powershell
terraform -chdir=infra apply
```

AWS gửi một email xác nhận nhận cảnh báo; bấm link trong đó.

Nếu báo `InsufficientDBInstanceCapacity`, thêm `db_instance_class = "db.t3.micro"` vào `infra/terraform.tfvars` rồi chạy lại.

File `infra/terraform.tfstate` chứa thông tin nhạy cảm và là thứ duy nhất nối Terraform với hạ tầng. Không commit, không xóa, và giữ một bản sao an toàn.

Không phải tạo khóa LLM: máy chủ gọi mô hình bằng quyền IAM của chính nó. Đưa ứng dụng lên (script chỉ đưa những gì đã commit):

```powershell
.venv-web/Scripts/python.exe scripts/aws.py deploy
```

Lần đầu mất 10–20 phút vì phải đóng gói mô hình bge-m3. Lệnh in ra địa chỉ web khi xong. Tạo tài khoản đăng nhập (mật khẩu tạm được gửi qua email):

```powershell
.venv-web/Scripts/python.exe scripts/aws.py add-user email-cua-ban@example.com
```

Mặc định là chuyên viên. Các vai trò khác thêm `--role manager` (trưởng phòng), `council` (hội đồng), `compliance` (tuân thủ) hoặc `admin` (quản trị). Mỗi tài khoản một vai trò và một email riêng; với Gmail có thể dùng dạng `ten+truongphong@gmail.com`, thư vẫn về cùng hộp thư:

```powershell
.venv-web/Scripts/python.exe scripts/aws.py add-user ten+truongphong@gmail.com --role manager
```

Khi chạy ở máy cá nhân, chọn vai trò ở góc dưới thanh bên trái để thử.

Kiểm tra trên điện thoại dùng 4G:

- [ ] `APP-014` ra **Duyệt**, `APP-015` ra **Từ chối**.
- [ ] Hỏi về vay mua ô tô: AI trả lời là không có quy định.
- [ ] Hai người chạy hai hồ sơ cùng lúc, kết quả không lẫn nhau.
- [ ] Khởi động lại EC2 trong Console khi đang chạy: lượt đó tự chạy tiếp, sau khoảng 2 phút kể từ khi máy lên.

**Chỉ dùng dữ liệu giả lập.** Dữ liệu và mô hình đều chạy ở Mumbai, tức là ngoài Việt Nam.

## 7. Vận hành

| Việc | Lệnh |
|---|---|
| Tắt để tiết kiệm | `.venv-web/Scripts/python.exe scripts/aws.py stop` |
| Bật lại | `.venv-web/Scripts/python.exe scripts/aws.py start` |
| Quay về bản cũ | `.venv-web/Scripts/python.exe scripts/aws.py deploy --tag <commit>` (3 image gần nhất) |
| Xem log | CloudWatch, nhóm `/finco/app` |
| Vào máy chủ | EC2 Console, chọn máy, Connect, Session Manager |
| Đổi mô hình | Sửa `llm_model`, `llm_api` trong `infra/terraform.tfvars`, chạy `terraform apply`, rồi `deploy` lại |
| Xem tiền mô hình | Billing, Bills, tìm Bedrock |

Khi tắt, ổ đĩa và IP tĩnh vẫn tính tiền. AWS tự bật lại RDS sau 7 ngày.

Xóa toàn bộ, **kể cả dữ liệu, không khôi phục được**:

```powershell
terraform -chdir=infra destroy
```

## 8. Tự động triển khai bằng GitHub Actions

Mỗi lần có commit mới trên `main`, workflow **CI** chạy toàn bộ kiểm tra. CI đạt thì workflow **Deploy AWS** tự đóng gói image, cập nhật máy chủ, cập nhật database và giao diện, rồi thử `/api/ready` trên web thật. CI lỗi thì không triển khai.

GitHub không giữ khóa AWS nào: mỗi lần chạy, nó mượn một quyền tạm chỉ dùng được từ nhánh `main` của đúng repo này.

Bật một lần. Thêm vào `infra/terraform.tfvars` (hai con số là mã của tài khoản và của repo, xem tại `https://api.github.com/repos/<owner>/<repo>`):

```hcl
github_repo = "DATOXIC@182952827/RAG_VDP@1410315434"
```

```powershell
terraform -chdir=infra apply
```

```powershell
terraform -chdir=infra output -raw github_deploy_role_arn
```

Chủ repo vào GitHub, **Settings → Secrets and variables → Actions → Variables → New repository variable**, tên `AWS_DEPLOY_ROLE_ARN`, giá trị là dòng vừa in ra.

| Việc | Cách làm |
|---|---|
| Triển khai | Gộp code vào `main` |
| Triển khai lại | Actions → Deploy AWS → Run workflow |
| Quay về bản cũ | Như trên, điền mã commit cũ vào ô `tag`. Database không quay lui theo |

Những điều cần nhớ:

- AWS đang tắt thì Deploy báo lỗi ngay và không đổi gì. Bật lại rồi bấm Run workflow.
- Deploy **không** chạy Terraform. Commit có sửa `infra/` thì chạy `terraform apply` trước khi gộp vào `main`.
- File trong `migrations/` đã chạy trên web thì không sửa nữa. Muốn đổi bảng thì thêm file có số mới, vì file trùng tên sẽ bị bỏ qua.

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

Mở http://localhost:5173. LLM lấy từ `.env` (mục 5). Muốn thử giao diện mà không gọi LLM thật, chạy `scripts/fake_llm.py` rồi đặt `LLM_PROVIDER=bedrock`, `LLM_API=responses`, `LLM_MODEL=fake`, `AWS_BEDROCK_BASE_URL=http://127.0.0.1:8200/v1` và `AWS_BEARER_TOKEN_BEDROCK=fake`.
