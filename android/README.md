# محمّل الوسائط — تطبيق أندرويد

تطبيق أندرويد (Java) بيلفّ yt-dlp و ffmpeg عن طريق مكتبة
[youtubedl-android](https://github.com/yausername/youtubedl-android)
(نسخة `io.github.junkfood02.youtubedl-android:0.18.1`).

## المميزات

- لصق رابط أو مشاركته من أي تطبيق
- فيديو باختيار الجودة (حتى 4K)، صوت MP3، صور (روابط مباشرة)
- قوائم تشغيل كاملة، متابعة نسبة التقدم، إلغاء
- التحميلات بتتسجل في `Download/media-downloader` عبر MediaStore (من غير أذونات تخزين على أندرويد 10+)
- واجهة عربية RTL داكنة، minSdk 24

## البناء

يحتاج JDK 17 و Android SDK (platform 33 + build-tools 33.0.2):

```bash
gradle assembleDebug
# الناتج: app/build/outputs/apk/debug/app-arm64-v8a-debug.apk (+ نسخة armeabi-v7a)
```

الـ APK بيتقسم حسب المعمارية (abi splits) عشان الحجم (~55MB لكل معمارية؛ مكتبة
بايثون المدمجة هي معظم الحجم). لو عايز universal APK شيل قسم `splits` من
`app/build.gradle`.

## ملاحظات

- yt-dlp بيتحدّث تلقائيًا من داخل التطبيق عند فتحه (best effort).
- مواقع DRM مش مدعومة، ومفيش دعم كوكيز في التطبيق حاليًا.
