# Kho ETHT

Dùng Python 3.12. Cài thư viện và chạy ứng dụng từ thư mục dự án.

```sh
python -m pip install -r requirements.txt uvicorn httpx
python -m uvicorn app:app
```

Mở http://127.0.0.1:8000/signup để đăng ký. Mỗi tài khoản chỉ thấy kho của mình. Tạo kho trống để nhập Excel hoặc chọn nạp dữ liệu mẫu để thử. Phiên đăng nhập kéo dài 12 giờ. Đăng xuất ở trang danh sách kho.

## Sử dụng dữ liệu cũ

Sao lưu trước khi chạy bản mới. Cấu hình KHO_DB trỏ đến đường dẫn tuyệt đối của kho gốc trên ổ đĩa bền vững. Dùng cùng biến môi trường cho máy chủ và lệnh quản trị. Sau khi xác minh người sở hữu tài khoản, quản trị viên chạy lệnh sau một lần, thay tên đăng nhập và tên kho cho phù hợp.

```sh
python attach_warehouse.py ten_dang_nhap "Kho chính"
```

Lệnh chỉ liên kết kho gốc với tài khoản đã tồn tại. Không chuyển quyền kho đã liên kết. Sao lưu nhất quán cả thư mục chứa kho gốc, tệp tài khoản có đuôi .accounts.db và các tệp kho .db. Đặt thư mục ngoài vùng phục vụ tệp công khai. Không dùng Vercel /tmp cho dữ liệu thật. Khi triển khai nội bộ, dùng HTTPS, giới hạn truy cập và tần suất đăng ký ở proxy.

## Sao lưu và phục hồi

Khi máy chủ đang chạy, mỗi ngày ứng dụng tự tạo một bản `kho-NĂM-THÁNG-NGÀY.zip` gồm tài khoản và mọi kho, giữ 30 bản gần nhất. Mặc định lưu vào thư mục `backup` cạnh dữ liệu. Tạo ngay một bản (thay bản của hôm nay): `python backup.py`, dùng cùng biến KHO_DB, KHO_BACKUP với máy chủ. Sao lưu lỗi được ghi vào log máy chủ và thử lại sau 5 phút.

Bản để cùng ổ đĩa không cứu được khi hỏng máy. Đặt biến KHO_BACKUP trỏ tới ổ khác, hoặc hằng ngày chép thư mục backup sang máy / dịch vụ lưu trữ khác. File zip chứa toàn bộ dữ liệu và mã băm mật khẩu, không để ở nơi công khai.

Sao lưu tự động không chạy trên Vercel, kể cả khi dùng Turso, vì ổ đĩa ở đó là tạm. Khi chạy dữ liệu thật trên Turso, cần có cách sao lưu database Turso riêng.

Phục hồi: dừng ứng dụng, chép thư mục dữ liệu hiện tại ra chỗ khác, giải nén file zip vào một thư mục dữ liệu trống, đặt KHO_DB trỏ tới file kho trong thư mục đó (giữ nguyên tên file gốc, ví dụ `kho.db`) rồi chạy lại. Nên thử phục hồi định kỳ.

## Giới hạn đăng nhập sai

Sai mật khẩu 5 lần từ một máy thì tài khoản đó bị khóa trên máy đó tối đa 15 phút. Một máy sai 30 lần trên mọi tài khoản cũng bị khóa. Bản demo không áp dụng. Khi chạy sau proxy, proxy phải gửi X-Forwarded-For và uvicorn phải tin proxy đó (mặc định chỉ tin 127.0.0.1, đổi bằng `--forwarded-allow-ips`), nếu không mọi người dùng bị tính chung một máy.

## Kiểm tra

Chạy riêng từng lệnh với dữ liệu tạm.

```sh
python test_app.py
python test_portal.py
```

Bảng chế cộng nhu cầu vật tư của tối đa 31 thành phẩm theo định mức từng mã. Nhập số bộ gốc và số bộ cần chế. Hệ thống tính phần dùng lại, phần cần xuất thêm và phần nhập lại. Kiểm tra tồn trước khi ghi. Trạng thái giao hàng được cập nhật thủ công trên từng phiếu nhập hoặc xuất và không làm thay đổi tồn kho.

## Hồ sơ, ảnh đại diện và ảnh bìa

Ở trang danh sách kho, bấm Sửa hồ sơ để đặt tên hiển thị, chọn ảnh đại diện và ảnh bìa có sẵn hoặc tải ảnh từ máy. Ảnh được cắt và thu nhỏ trên trình duyệt trước khi gửi, máy chủ chỉ nhận JPG, PNG, WebP tối đa 400 KB. Chủ kho và quản lý đổi được ảnh bìa của kho. Ảnh tải lên nằm trong file anh.db cạnh kho.db, đã có trong bản sao lưu tự động.

Trong kho, nhấn Ctrl + K để tìm nhanh mã hàng hoặc trang. Các ô chọn mã gõ tìm được, không cần dấu. Trên điện thoại, chọn "Thêm vào màn hình chính" trong trình duyệt để mở kho như một ứng dụng.

## Nạp phiếu chế hàng

Trang Bảng chế nhận mọi file Excel (.xlsx, .xlsm, .xls). File đúng mẫu (Hàng xuất chế, Hàng cần xuất, Hàng nhập lại) thì tự đọc. File dạng khác thì chọn cột tên, mã, số lượng, đặt loại cho từng dòng, bấm Kiểm tra phiếu rồi Ghi phiếu. Kho phải có đủ hàng trừ thì mới ghi được.

## Thứ tự hiển thị

Danh sách mã, bảng tổng quan, phiếu kiểm kê và định mức hiện theo thứ tự dòng trong file Excel đã nạp. Muốn đổi thứ tự thì xếp lại dòng trong file rồi nạp lại, số tồn không đổi nếu file giữ nguyên số. Mã thêm tay nằm cuối danh sách.

## Điện thoại, tem QR và file APK

Hướng dẫn bằng hình nằm ở /huong-dan (file huong-dan.html, ảnh trong img/hd). iPhone thêm trang vào màn hình chính bằng Safari. Android cài file /kho-etht.apk hoặc thêm vào màn hình chính bằng Chrome.

APK chỉ là vỏ mở trang kho bằng Chrome, nên sửa web thì không phải dựng lại APK. Khi đổi tên miền, biểu tượng hoặc lối tắt thì dựng lại: tăng versionCode trong android/build.gradle, rồi chạy

```sh
cd android
KHOA_KHO=/đường-dẫn/khoa.properties gradle assembleRelease
cp build/outputs/apk/release/kho-etht-release.apk ../img/kho-etht.apk
```

Khoá ký (kho-etht.keystore và khoa.properties) không nằm trong repo. Mất khoá thì phải ký bằng khoá mới, sửa mã trong img/assetlinks.json, và mọi người phải gỡ app cũ trước khi cài bản mới.

Nhân viên quên mật khẩu: quản trị viên vào trang Người dùng của kho, bấm Đặt lại mật khẩu.

## Bản demo Vercel

Khi có biến VERCEL và chưa đặt KHO_DB, ứng dụng tạo sẵn tài khoản công khai trong SQLite riêng và điền sẵn thông tin đăng nhập. Đăng ký bị vô hiệu hóa. Lần đăng nhập đầu tiên tạo Kho mẫu ETHT. Mọi người dùng thử dùng chung dữ liệu trên cùng một instance. Không nhập dữ liệu thật. Khi instance thay đổi, cần đăng nhập lại và kho có thể trở về dữ liệu mẫu.

Máy chủ riêng chạy không có biến VERCEL sẽ dùng luồng tài khoản riêng. Không chuyển file .demo.accounts.db hoặc kho demo sang dữ liệu vận hành.
