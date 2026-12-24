// Đường dẫn của ứng dụng (/ho-so/APP-001) không phải file: trả index.html. File có đuôi thì giữ nguyên.
function handler(event) {
  var request = event.request;
  if (request.uri.split("/").pop().indexOf(".") === -1) request.uri = "/index.html";
  return request;
}
