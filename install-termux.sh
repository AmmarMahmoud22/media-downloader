#!/usr/bin/env bash
# محمّل الوسائط — تثبيت على أندرويد عن طريق Termux
# شغّله جوه Termux:  bash install-termux.sh
set -e

echo "==> تحديث الحزم وتثبيت python و ffmpeg و git"
pkg update -y
pkg install -y python ffmpeg git

echo "==> تثبيت yt-dlp و gallery-dl"
python -m pip install --upgrade pip
python -m pip install --upgrade yt-dlp gallery-dl

echo "==> طلب إذن الوصول للتخزين (هتظهر رسالة من أندرويد — اضغط سماح/Allow)"
termux-setup-storage

echo
echo "تم التثبيت ✅"
echo "التشغيل:  cd media-downloader && bash start.sh"
echo "وبعدين افتح في متصفح التابلت:  http://127.0.0.1:8756"
echo "الملفات بتنزل في مجلد Download/media-downloader — تلاقيها من مدير الملفات"
