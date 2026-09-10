"""Tầng data access, tách theo domain nghiệp vụ.

Mỗi module nhận `pool: ConnectionPool` làm tham số đầu tiên (không giữ state
riêng) — cùng convention module hàm thuần đã dùng ở coco_merge.py/
versioning.py/sources.py, vốn nhận `database: DatabaseConnector` ở tầng ứng
dụng cao hơn. `storage_api.database.DatabaseConnector` là facade mỏng compose
lại toàn bộ các module này thành 1 object duy nhất cho caller bên ngoài.
"""
