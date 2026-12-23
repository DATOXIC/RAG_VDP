# Plan nâng cấp FinCo thành dịch vụ thẩm định tín dụng trên cloud

> Lập ngày 24/12/2026, dựa trên code ở commit `588fc4c`. Trạng thái: **chờ duyệt, chưa sửa code**.
>
> File này khác với `PLAN.md` cũ của đồ án (đã xóa khỏi repo). Các ghi chú "PLAN.md mục 6.3", "mục 6.4" trong code trỏ tới bản cũ đó.

## 1. Mục tiêu

Biến FinCo từ công cụ dòng lệnh cho một người dùng thành dịch vụ web để nhân viên tín dụng làm việc hằng ngày: đăng nhập, tạo hồ sơ, nhận đề xuất của AI, phê duyệt đúng thẩm quyền và tra cứu lại được mọi quyết định.

**Nguyên tắc xuyên suốt: AI đề xuất, code kiểm tra, con người quyết định.** Cấu hình tốt nhất đạt 34/37 ca đánh giá, tức là vẫn có ca sai. Mức đó dùng tốt để hỗ trợ, nhưng không đủ để tự động duyệt tiền.

### Ngoài phạm vi

- Giải ngân, thu nợ, kết nối core banking hoặc CIC.
- Cổng tự nộp hồ sơ cho khách vay. Người dùng là nhân viên nội bộ.
- OCR chứng từ. Nhân viên xem file và tự đánh dấu loại chứng từ.
- Chạy nhiều vùng hoặc nhiều máy chủ dự phòng (hướng mở rộng ở mục 11).

## 2. Khoảng cách giữa hiện tại và dịch vụ thật

Các chính sách trong `data/policies/` đã mô tả sẵn nghiệp vụ, nên được dùng làm bản yêu cầu.

| # | Yêu cầu thực tế | Hiện trạng trong code | Mức |
|---|---|---|---|
| 1 | Dùng qua web, nhiều người cùng lúc | Chỉ có CLI (`chat.py`, `run.py`) | Chặn |
| 2 | Đăng nhập, phân quyền; nhân viên chỉ xem hồ sơ được giao (CP-11 mục 1.2) | Không có khái niệm người dùng | Chặn |
| 3 | Ba cấp duyệt: chuyên viên đến 200 triệu, trưởng phòng đến 500 triệu, trên đó là hội đồng (CP-04). Hồ sơ nhân viên FinCo luôn lên hội đồng (CP-06) | `escalate` chỉ là một nhãn, không ai xử lý tiếp | Chặn |
| 4 | Không cấp nào được duyệt hồ sơ vượt trần DTI (CP-06 mục 3.1) | Khi `FINCO_CRITIC=0`, `submit_decision` chỉ kiểm tra **đã tính** DTI, không so với trần và không xét số tiền | Chặn |
| 5 | Mỗi lượt AI chỉ tác động đúng hồ sơ đang xử lý | `submit_decision` nhận mọi `app_id` do LLM đưa ra. Ghi chú hồ sơ chứa lệnh giả có thể lái sang hồ sơ khác | Chặn |
| 6 | Phản hồi nhanh | Mỗi lượt khởi động MCP mới và nạp lại mô hình (~15 giây) | Chặn |
| 7 | Việc chạy lâu không làm treo web | Thẩm định trung vị **266 giây**, tối đa 509; hỏi đáp trung vị 47 giây (log `eval_20261014_202454`), phần lớn do hạn mức Groq miễn phí (mục 8) | Chặn |
| 8 | `need_info` được thay bằng quyết định mới khi đã bổ sung hồ sơ (CP-07 mục 3.3) | Khóa chính `app_id` chặn mọi lần ghi thứ hai | Cao |
| 9 | Ghi nhật ký **xem và sửa** hồ sơ, lưu 12 tháng, chỉ Ban Tuân thủ đọc (CP-11 mục 4) | Chỉ có trace của agent trong file JSON | Cao |
| 10 | Tạo hồ sơ mới, đính kèm chứng từ | Chỉ nạp từ `applications.json`; chứng từ chỉ là mã | Cao |
| 11 | Hạn chế dữ liệu cá nhân gửi ra ngoài | `render_application` gửi cả **họ tên** khách cho LLM | Cao |
| 12 | Lưu trữ và xóa đúng hạn: 10 năm hoặc 2 năm (CP-11 mục 2) | Chưa có | Trung bình |
| 13 | Cập nhật chính sách an toàn | Sửa file, tự dựng lại index, không có bước duyệt | Trung bình |
| 14 | Sao lưu, giám sát, triển khai tự động | Chưa có; repo chưa có CI | Cao |

**Phần giữ lại:** vòng lặp agent, 5 tool MCP, truy xuất hybrid lọc theo ngày hiệu lực, bộ đánh giá 37 ca và các unit test. Đây là phần giá trị nhất, nên plan bọc quanh nó chứ không viết lại.

## 3. Người dùng và quy trình

| Vai trò | Quyền |
|---|---|
| Chuyên viên (`officer`) | Tạo hồ sơ, tải chứng từ, chạy AI, quyết định hồ sơ được giao trong mức 200 triệu |
| Trưởng phòng (`manager`) | Phân công, duyệt hồ sơ trên 200 đến 500 triệu, cho phép sửa quyết định |
| Hội đồng (`council`) | Duyệt hồ sơ trên 500 triệu và hồ sơ của nhân viên FinCo |
| Tuân thủ (`compliance`) | Đọc nhật ký truy cập, duyệt phiên bản chính sách; không duyệt vay |
| Quản trị (`admin`) | Quản lý tài khoản và cấu hình; không xem nội dung hồ sơ |

```text
nháp ──nộp──> đã nộp ──> AI đang xử lý ──> chờ chuyên viên
                              │                  │
                              └─ lỗi: chờ        ├─> từ chối
                                 chuyên viên,    ├─> cần bổ sung ──bổ sung──> đã nộp
                                 không có        ├─> duyệt (≤ 200 triệu)
                                 đề xuất AI      ├─> chờ trưởng phòng ─┐
                                                 └─> chờ hội đồng ─────┴─> duyệt / từ chối / cần bổ sung
```

Quy tắc bắt buộc, đặt trong code chứ không đặt trong prompt:

1. Đề xuất của AI lưu ở bảng riêng và **không bao giờ** tự thành quyết định chính thức.
2. Khi quyết định khác với đề xuất AI hoặc khác với kết quả kiểm tra của code, người duyệt phải nhập lý do.
3. Không ai được duyệt vượt trần DTI hoặc vượt thẩm quyền, kể cả gọi thẳng API.
4. Người đã chuyển hồ sơ lên cấp trên không được tự duyệt ở cấp trên.
5. Quyết định cũ không bị ghi đè. Mỗi lần thay đổi là một bản ghi mới, có người thực hiện và lý do.
6. AI hỏng thì nhân viên vẫn thẩm định tay được.

## 4. Kiến trúc

```text
                         Người dùng
                             │ HTTPS
                       ┌─────▼──────┐      ┌─────────┐
                       │ CloudFront │      │ Cognito │ đăng nhập, MFA, nhóm quyền
                       └──┬──────┬──┘      └─────────┘
                    /*    │      │ /api/*
              ┌───────────▼┐   ┌─▼──────────── EC2 (Docker Compose) ─────────┐
              │ S3: web    │   │  api ──────────> SQS ──────────> worker     │
              └────────────┘   │                                    │        │
              ┌────────────┐   │  embed (bge-m3) <── MCP (mỗi lượt ◄┘        │
              │S3: chứng từ│◄──┤                     một tiến trình)         │
              │  + index   │   └──────┬───────────────────────────┬──────────┘
              └────────────┘          │                           │ HTTPS
                               ┌──────▼───────────┐        ┌──────▼──────┐
                               │ RDS PostgreSQL   │        │  Groq API   │
                               │ (mạng riêng)     │        └─────────────┘
                               └──────────────────┘
        Dùng chung: Parameter Store · CloudWatch + SNS · ECR · AWS Budgets
```

### Dịch vụ AWS

| Dịch vụ | Vai trò | Vì sao cần |
|---|---|---|
| **EC2** | Chạy api, worker, embed | Mô hình cần khoảng 1,9 GB RAM, cấp phát tới 3,6 GB (đo trên máy dev), và phải luôn nằm sẵn trong bộ nhớ |
| **S3** | Web tĩnh, chứng từ, index chính sách | Rẻ, bền, có quản lý phiên bản |
| **CloudFront** | HTTPS và điểm vào duy nhất | Web và API chung tên miền, không cần cấu hình CORS |
| **RDS PostgreSQL** | Hồ sơ, quyết định, nhật ký | Nhiều người ghi đồng thời, tự sao lưu, khôi phục theo thời điểm |
| **SQS** | Hàng đợi thẩm định, kèm hàng đợi lỗi | Tác vụ vài phút không mất khi máy khởi động lại |
| **Cognito** | Tài khoản, MFA, nhóm quyền | Không tự lưu mật khẩu |
| Parameter Store | Khóa Groq, mật khẩu DB | Không để bí mật trong code hoặc image |
| CloudWatch, SNS | Log, chỉ số, cảnh báo qua email | Biết lỗi trước người dùng |
| ECR | Lưu image theo phiên bản | Quay lui về bản trước nhanh |

Đủ yêu cầu "ít nhất 3 dịch vụ" ngay từ mốc M1.

### Các quyết định thiết kế chính

| Quyết định | Lý do | Phương án đã loại |
|---|---|---|
| **Tách `embed` thành dịch vụ riêng**, `dense.embed()` gọi HTTP khi có `FINCO_EMBED_URL` | Nạp mô hình một lần. Tiến trình MCP khi đó khởi động khoảng 1,2 giây vì không cần PyTorch | Nạp lại mỗi lượt như hiện nay |
| **Giữ một tiến trình MCP cho mỗi lượt chạy** | `tools.py` có trạng thái toàn cục (`_ACTIVE_APP_ID`, `_DTI_DONE`). Dùng chung có thể lấy ngày nộp của hồ sơ này áp cho người dùng khác, dẫn đến sai phiên bản CP-01 | Một MCP server dùng chung |
| **Truyền ngữ cảnh lượt chạy vào MCP** (`run_id`, `app_id`, người dùng) qua biến môi trường của tiến trình con | Tool tự từ chối hồ sơ ngoài phạm vi, không phụ thuộc LLM có nghe lời hay không | Chỉ dặn trong prompt |
| **EC2 + Docker Compose** | Một máy là đủ cho quy mô đầu, dễ hiểu và dễ gỡ lỗi | App Runner (đã ngừng nhận khách mới từ 30/04/2026); ECS (để dành cho mục 11) |
| **Giữ SQLite cho CLI, test, đánh giá; PostgreSQL cho web** | Số liệu đồ án vẫn tái lập được. `store/db.py` là lớp duy nhất chạm DB nên tách được | Bỏ hẳn SQLite |
| **FastAPI, React + TypeScript (Vite)** | Kiểm tra dữ liệu và tài liệu API tự sinh; giao diện nhiều màn hình, nhiều vai trò | Streamlit, Gradio |
| **Terraform** cho hạ tầng | Dựng lại được, xem trước thay đổi | Bấm tay trên console |

Đồ án giới hạn thư viện, nên thư viện mới nằm ở `requirements-web.txt`; `requirements.txt` giữ nguyên. Đánh tag `do-an` trước khi bắt đầu để luôn quay lại được bản nộp.

## 5. Dữ liệu và API

### Bảng PostgreSQL

| Bảng | Nội dung chính |
|---|---|
| `users` | Mã Cognito, vai trò, phòng ban, trạng thái |
| `applications` | Như dataclass `Application`, thêm trạng thái, người tạo, người được giao, hạn lưu trữ |
| `documents` | Hồ sơ, loại chứng từ (`CCCD`, `HDLD`...), khóa S3, mã băm, người tải lên |
| `runs` | Lượt chạy AI: trạng thái, mô hình, bản prompt, bản index, token, thời gian, lỗi |
| `run_steps` | Từng lời gọi tool, thay cho file JSON trong `logs/sessions/` |
| `recommendations` | Đề xuất của AI và kết quả kiểm tra của code |
| `decisions` | Quyết định của con người, **nhiều bản ghi mỗi hồ sơ**, chỉ thêm |
| `policy_versions` | Bản chính sách, các ngưỡng có cấu trúc, trạng thái, người duyệt |
| `access_log` | Ai, lúc nào, xem hoặc sửa hồ sơ nào; tài khoản ứng dụng chỉ có quyền thêm |

### API chính

```text
GET    /api/applications                 danh sách theo quyền, lọc, phân trang
POST   /api/applications                 tạo hồ sơ nháp
GET    /api/applications/{id}            chi tiết (có ghi access_log)
PATCH  /api/applications/{id}            sửa khi nháp hoặc cần bổ sung
POST   /api/applications/{id}/submit     nộp, tự tạo lượt chạy AI
POST   /api/applications/{id}/documents  cấp đường dẫn tải thẳng lên S3
POST   /api/applications/{id}/runs       chạy lại AI, trả 202 và run_id
GET    /api/runs/{id}                    trạng thái và các bước (web hỏi định kỳ)
POST   /api/applications/{id}/decisions  quyết định của con người
POST   /api/questions                    hỏi đáp chính sách, trả 202 và run_id
GET    /api/access-log                   chỉ vai trò tuân thủ
GET    /api/health, /api/ready           kiểm tra sống và sẵn sàng
```

Mọi lệnh tạo hoặc quyết định nhận `Idempotency-Key`, nên bấm hai lần không tạo hai bản ghi.

## 6. Kiểm tra chéo bằng luật

Thêm `rules.py` tính kết quả bằng code thuần theo đúng thứ tự CP-04 mục 2: điều kiện loại trừ, chứng từ, DTI, thẩm quyền. Các ngưỡng lấy từ `policy_versions` theo ngày nộp, không ghi cứng trong code.

| So sánh | Hệ thống làm gì |
|---|---|
| AI và luật giống nhau | Hiện đề xuất bình thường |
| Khác quyết định | Cảnh báo đỏ, nêu điểm lệch, buộc nhập lý do |
| Cùng quyết định, khác mã lý do | Cảnh báo vàng, dùng mã do luật tính |
| AI lỗi hoặc quá thời gian | Hiện kết quả luật, ghi rõ không có đề xuất AI |

**Đã thử tính khả thi:** bản nháp khoảng 20 dòng, dùng lại `compute_dti`, khớp **21/21** hồ sơ mẫu về quyết định, mã lý do và DTI. Lớp này sửa được loại lỗi mà README ghi nhận ở hồ sơ `APP-018` (đúng quyết định, sai mã lý do). Bản nháp còn ghi cứng ngưỡng; bản chính thức phải lấy ngưỡng theo phiên bản chính sách.

## 7. Bảo mật và dữ liệu cá nhân

**Quy tắc cứng: chỉ dùng dữ liệu giả lập cho tới khi hoàn tất mục "Pháp lý" bên dưới.**

| Lớp | Biện pháp |
|---|---|
| Truy cập | Cognito, bắt buộc MFA với cấp duyệt; API kiểm tra vai trò **và** quyền trên từng hồ sơ |
| LLM | Bỏ họ tên khỏi nội dung gửi đi; bật Zero Data Retention trong tài khoản Groq; khóa tool vào đúng hồ sơ |
| Prompt injection | Ghi chú hồ sơ là dữ liệu không tin cậy; tool chặn bằng code; có bộ test tấn công riêng |
| Mạng | RDS không có IP công khai; EC2 chỉ nhận kết nối từ CloudFront; quản trị qua Session Manager, không mở SSH |
| Bí mật | Parameter Store mã hóa; EC2 dùng IAM role; GitHub dùng OIDC, không lưu khóa AWS |
| Chứng từ | Bucket riêng tư, đường dẫn hết hạn sau vài phút, giới hạn loại file và dung lượng |
| Lạm dụng | Giới hạn lượt theo người dùng; trần chi tiêu Groq theo ngày; AWS Budgets |
| Log | Không ghi họ tên, thu nhập hoặc nội dung chứng từ vào CloudWatch |
| Lưu trữ | Tác vụ hằng ngày tìm hồ sơ quá hạn theo CP-11; ẩn danh sau khi tuân thủ xác nhận |

**Pháp lý (cần người có chuyên môn xác nhận).** Luật Bảo vệ dữ liệu cá nhân 91/2025/QH15 có hiệu lực từ 01/01/2026, có điều riêng cho lĩnh vực tài chính và tín dụng, kèm Nghị định 356/2025/NĐ-CP. Kiến trúc này lưu dữ liệu ở Singapore và gửi một phần cho Groq, nên phải làm rõ quy định chuyển dữ liệu ra nước ngoài trước khi nhận khách thật. Plan này không phải tư vấn pháp lý.

## 8. Độ tin cậy và vận hành

Mục tiêu ban đầu (đề xuất, chỉnh lại sau khi có số đo thật):

| Chỉ số | Mục tiêu |
|---|---|
| Thời gian hoạt động | 99% mỗi tháng (ngừng tối đa khoảng 7 giờ) |
| API thường (danh sách, chi tiết) | p95 dưới 500 ms |
| Hỏi đáp chính sách | p95 dưới 30 giây |
| Thẩm định một hồ sơ | p95 dưới 120 giây, không tính lúc xếp hàng |
| Lượt chạy AI hoàn tất | Từ 97% trở lên |
| Mất dữ liệu tối đa / khôi phục trong | 5 phút / 2 giờ |

Hai mục tiêu thời gian của AI **chưa đạt được với cấu hình đã đo**. Log cho thấy khóa Groq khi đó bị giới hạn **8.000 token/phút**, trong khi một lượt thẩm định cần khoảng 28.000 token, tức là riêng việc chờ hạn mức đã mất vài phút. Có lượt `APP-018` lỗi hẳn vì một lần gọi vượt 8.000 token (HTTP 413). Vì vậy **gói Groq trả phí (Dev Tier, tài liệu ghi 250.000 token/phút) là điều kiện bắt buộc**, và phải đo lại trước khi cam kết các con số trên.

- **LLM lỗi hoặc hết hạn mức:** hiện `llm.py` có thể ngủ tới 30 phút. Worker sẽ trả việc về hàng đợi kèm độ trễ, tối đa 3 lần rồi chuyển hàng đợi lỗi và báo cho chuyên viên.
- **Nhà cung cấp dự phòng:** `llm.py` nhận mọi endpoint tương thích OpenAI nên thêm được nguồn thứ hai. Phải chạy bộ 37 ca trước khi dùng.
- **Cảnh báo:** hàng đợi lỗi có việc, tỷ lệ lỗi API trên 2%, việc chờ quá 5 phút, RAM hoặc ổ đĩa trên 85%, chi phí vượt ngưỡng.
- **Theo dõi chất lượng AI:** tỷ lệ AI khớp luật và tỷ lệ con người sửa đề xuất. Đây là tín hiệu sớm nhất khi mô hình hoặc chính sách có vấn đề.
- **Sao lưu:** RDS giữ 7 ngày; S3 bật phiên bản; **diễn tập khôi phục** trước khi go-live.

## 9. Lộ trình

Mỗi mốc đều cho ra một bản chạy được. Không chuyển mốc khi chưa đạt điều kiện hoàn thành.

### M0. Chuẩn bị

- [x] Chốt các câu hỏi ở mục 12.
- [x] Đánh tag `do-an`, tạo nhánh làm việc.
- [ ] AWS: bật MFA cho root, tạo người dùng quản trị riêng, **đặt cảnh báo ngân sách trước khi tạo tài nguyên**.
- [ ] Tạo khóa Groq, **nâng lên Dev Tier** (lý do ở mục 8), bật Zero Data Retention.
- [ ] Đo lại thời gian một lượt thẩm định với khóa mới.
- [x] GitHub Actions chạy unit test hiện có. *(Đã viết; chạy lần đầu khi push.)*

**Xong khi:** CI xanh, cảnh báo ngân sách gửi được email.

### M1. Online sớm

Một vai trò chuyên viên, dữ liệu mẫu, đi hết luồng từ web tới AI rồi quay lại.

- [x] Tách dịch vụ `embed`; so sánh vector và kết quả truy xuất với bản cũ.
- [x] Bỏ phụ thuộc của `src/finco/agent.py` vào `eval.verifier`.
- [x] Khóa lượt chạy vào một hồ sơ; bỏ họ tên khỏi nội dung gửi LLM.
- [x] Lớp dữ liệu PostgreSQL, migration, nạp 21 hồ sơ mẫu.
- [ ] FastAPI, worker SQS, đăng nhập Cognito. *(Mã đã xong; SQS và Cognito chờ thử trên AWS.)*
- [ ] Web: đăng nhập, danh sách, chi tiết, chạy AI và xem từng bước, hỏi đáp. *(Đã chạy ở máy; phần đăng nhập chờ thử với Cognito.)*
- [ ] Terraform: mạng, EC2, RDS, S3, CloudFront, SQS, Cognito, ECR, Parameter Store. *(Đã viết, mới kiểm tra cú pháp; chờ `terraform validate` và `apply`.)*

**Xong khi:**
- Từ điện thoại dùng 4G: `APP-014` ra `approve`, `APP-015` ra `reject`, câu hỏi vay mua ô tô bị từ chối.
- Hai người chạy cùng lúc không lẫn dữ liệu.
- Khởi động lại máy giữa chừng, lượt chạy vẫn hoàn tất.
- Bộ 37 ca không kém mức 34/37 (chạy lại nếu lệch 1–2 ca, vì LLM có dao động).

### M2. Đủ nghiệp vụ

- [ ] Năm vai trò, phân công hồ sơ, quyền trên từng hồ sơ.
- [ ] `rules.py` và cảnh báo lệch giữa AI và luật.
- [ ] Ba cấp duyệt, lịch sử quyết định, luồng bổ sung hồ sơ.
- [ ] Tạo và sửa hồ sơ, tải chứng từ lên S3.
- [ ] Nhật ký truy cập và màn hình cho tuân thủ.
- [ ] Bảng việc cần làm theo vai trò.

**Xong khi:**
- `rules.py` bản chính thức khớp toàn bộ 21 hồ sơ mẫu.
- Test tự động chứng minh: chuyên viên không duyệt được 201 triệu; không ai duyệt được hồ sơ vượt trần DTI; không xem được hồ sơ của người khác.
- Hồ sơ `need_info` được bổ sung rồi duyệt, vẫn còn đủ lịch sử.

### M3. Vận hành thật (go-live)

- [ ] CI/CD: test, build image, lên staging, duyệt tay, lên production, quay lui một lệnh.
- [ ] Log có cấu trúc, bảng theo dõi, cảnh báo.
- [ ] Tên miền riêng và HTTPS cho cả chặng CloudFront tới EC2.
- [ ] Test tải với LLM giả; test tấn công prompt; quét lỗ hổng thư viện và image.
- [ ] Diễn tập khôi phục DB và diễn tập Groq ngừng hoạt động.
- [ ] Tài liệu vận hành: triển khai, quay lui, xử lý sự cố, khóa tài khoản.

**Xong khi:** đạt các mục tiêu ở mục 8 trong 7 ngày liên tục và khôi phục DB trong 2 giờ.

### M4. Tự quản lý chính sách

- [ ] Tải bản chính sách mới, dựng index theo phiên bản, lưu S3.
- [ ] Chạy đo truy xuất và bộ hồ sơ mẫu tự động, hiện phần thay đổi so với bản đang dùng.
- [ ] Tuân thủ duyệt; bản mới tự áp dụng theo ngày hiệu lực; quay lui được.
- [ ] Tác vụ xử lý hồ sơ hết hạn lưu trữ.
- [ ] Báo cáo: số hồ sơ, tỷ lệ duyệt, thời gian xử lý, tỷ lệ sửa đề xuất AI.

**Xong khi:** đổi được một ngưỡng của CP-01 từ giao diện mà không cần deploy, và hồ sơ cũ vẫn áp dụng bản cũ.

### Ai làm gì

| Claude | Bạn |
|---|---|
| Viết code, test, Terraform, CI/CD, tài liệu | Duyệt plan và các câu hỏi ở mục 12 |
| Chạy test, đo hiệu năng, sửa lỗi | Đăng nhập AWS, nhập khóa và mật khẩu, thanh toán |
| Hướng dẫn từng bước trên console | Xác nhận trước mỗi lần tạo tài nguyên tốn tiền |

## 10. Chi phí ước tính

Vùng Singapore, chạy 24/7, một môi trường:

| Khoản | USD/tháng |
|---|---|
| EC2 t3.large (0,1056/giờ) | ~77 |
| RDS db.t4g.micro (~0,025/giờ) | ~18 |
| Ổ đĩa EC2, ổ đĩa RDS, IP tĩnh | ~11 |
| S3, CloudFront, SQS, CloudWatch, ECR | ~2–5 |
| Cognito (miễn phí 10.000 người dùng/tháng) | 0 |
| **Tổng AWS** | **~110** |
| Groq, 1.000 lượt thẩm định (trung vị ~28.000 token/lượt) | dưới 10 |

- EC2 và RDS lấy từ trang tổng hợp giá; ổ đĩa, IP và dịch vụ nhỏ là ước lượng. Kiểm tra lại bằng AWS Pricing Calculator trước khi tạo.
- **Tiết kiệm nhất:** ở M1 và M2 chỉ bật EC2, RDS khi làm việc hoặc demo. Lưu ý RDS tự bật lại sau 7 ngày. Staging dùng xong thì xóa bằng Terraform.
- **Tài khoản mới** có thể được tới 200 USD credit. Gói miễn phí có thể giới hạn loại máy; nếu không chọn được t3.large thì tìm máy 8 GB có nhãn "Free tier eligible".
- Tên miền riêng ở M3 tính thêm theo năm.

## 11. Rủi ro và hướng mở rộng

| Rủi ro | Giảm thiểu |
|---|---|
| AI đề xuất sai | Kiểm tra bằng luật, con người quyết định, theo dõi tỷ lệ sửa |
| Người duyệt bấm theo AI mà không đọc | Hiện căn cứ và số liệu trước đề xuất; tuân thủ kiểm tra ngẫu nhiên |
| Groq chậm, đổi giá hoặc ngừng mô hình | Hàng đợi, nguồn dự phòng, bộ 37 ca làm cửa kiểm tra |
| Một máy EC2 là điểm hỏng duy nhất | Dữ liệu nằm ngoài máy (RDS, S3, SQS); dựng máy mới từ image |
| Phát sinh chi phí ngoài dự kiến | Cảnh báo ngân sách từ M0, trần Groq, xóa staging |
| Phạm vi quá lớn | M1 đã là sản phẩm dùng được; có thể dừng ở bất kỳ mốc nào |

**Khi cần mở rộng:** chuyển sang ECS Fargate với nhiều bản api và worker, RDS Multi-AZ, thêm WAF. Các container giữ nguyên nên không phải viết lại ứng dụng.

## 12. Câu hỏi cần chốt

| # | Câu hỏi | Mặc định nếu không có ý kiến |
|---|---|---|
| 1 | "3 dịch vụ cloud" là 3 dịch vụ AWS hay 3 nhà cung cấp? | 3 dịch vụ AWS |
| 2 | Làm tới mốc nào? | Duyệt từng mốc, bắt đầu với M0 và M1 |
| 3 | Ngân sách mỗi tháng? | Cảnh báo ở 20, 50 và 100 USD |
| 4 | Có hạn nộp hoặc ngày demo không? | Không có |
| 5 | Repo thuộc tài khoản `DATOXIC`. Làm tiếp ở đó hay tách repo riêng? | Tách repo riêng, vì CI/CD cần quyền quản trị repo |
| 6 | Hội đồng duyệt bằng biểu quyết hay một người ghi kết quả họp? | Một người ghi, đính kèm biên bản |
| 7 | Có dùng dữ liệu khách thật không? | Không, chỉ dữ liệu giả lập |

## 13. Nguồn

- Giá: [EC2 t3.large Singapore](https://www.doit.com/compute/spot/ap-southeast-1/t3.large), [RDS db.t4g.micro](https://sparecores.com/database/aws/db.t4g.micro), [Cognito](https://aws.amazon.com/cognito/pricing), [Groq gpt-oss-120b](https://console.groq.com/docs/model/openai/gpt-oss-120b.md), [AWS Free Tier](https://aws.amazon.com/free)
- [App Runner ngừng nhận khách mới](https://docs.aws.amazon.com/ja_jp/apprunner/latest/dg/apprunner-availability-change.html)
- [Chính sách dữ liệu của Groq](https://console.groq.com/docs/your-data)
- [Luật 91/2025/QH15](https://thuvienphapluat.vn/van-ban/Bo-may-hanh-chinh/Luat-Bao-ve-du-lieu-ca-nhan-2025-so-91-2025-QH15-625628.aspx)
- Số đo hiệu năng: log `logs/eval_20261014_202454.jsonl` và phép đo trên máy dev ngày 24/12/2026
