package com.ammar.mediadownloader;

import android.Manifest;
import android.app.Activity;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.provider.MediaStore;
import android.text.TextUtils;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.MimeTypeMap;
import android.widget.ArrayAdapter;
import android.widget.BaseAdapter;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ListView;
import android.widget.ProgressBar;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;

import com.yausername.ffmpeg.FFmpeg;
import com.yausername.youtubedl_android.YoutubeDL;
import com.yausername.youtubedl_android.YoutubeDLException;
import com.yausername.youtubedl_android.YoutubeDLRequest;

import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class MainActivity extends Activity {

    private static final int BG = Color.rgb(18, 18, 24);
    private static final int CARD = Color.rgb(30, 30, 42);
    private static final int ACCENT = Color.rgb(124, 77, 255);
    private static final int TXT = Color.rgb(235, 235, 245);
    private static final int TXT_DIM = Color.rgb(150, 150, 165);
    private static final int GREEN = Color.rgb(46, 204, 113);
    private static final int RED = Color.rgb(231, 76, 60);

    private EditText urlInput;
    private RadioGroup modeGroup;
    private Spinner qualitySpinner;
    private CheckBox playlistBox;
    private Button downloadBtn;
    private TextView engineStatus;
    private ListView taskList;
    private TaskAdapter adapter;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private volatile boolean engineReady = false;

    private PowerManager.WakeLock wakeLock;

    // ---------------- lifecycle ----------------

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        buildUi();
        handleShare(getIntent());
        if (Build.VERSION.SDK_INT <= 28) {
            requestPermissions(new String[]{Manifest.permission.WRITE_EXTERNAL_STORAGE}, 1);
        }
        initEngine();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        handleShare(intent);
    }

    @Override
    protected void onDestroy() {
        releaseWakeLock();
        super.onDestroy();
    }

    private void handleShare(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return;
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        if (text == null) return;
        Matcher m = Pattern.compile("https?://\\S+").matcher(text);
        if (m.find()) urlInput.setText(m.group());
    }

    // ---------------- ui ----------------

    private GradientDrawable rounded(int color, int radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(dp(radiusDp));
        return d;
    }

    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density + 0.5f);
    }

    private TextView label(String text, float sp, int color) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(sp);
        t.setTextColor(color);
        return t;
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(16), dp(16), dp(16), dp(8));
        root.setBackgroundColor(BG);
        root.setLayoutDirection(View.LAYOUT_DIRECTION_RTL);
        setContentView(root);

        TextView title = label("محمّل الوسائط 🎬", 22, TXT);
        title.setTypeface(null, android.graphics.Typeface.BOLD);
        root.addView(title);

        TextView sub = label("فيديو · صوت MP3 · صور · قوائم تشغيل", 13, TXT_DIM);
        LinearLayout.LayoutParams subLp = new LinearLayout.LayoutParams(-1, -2);
        subLp.setMargins(0, 0, 0, dp(12));
        sub.setLayoutParams(subLp);
        root.addView(sub);

        urlInput = new EditText(this);
        urlInput.setHint("الصق الرابط هنا");
        urlInput.setHintTextColor(TXT_DIM);
        urlInput.setTextColor(TXT);
        urlInput.setTextSize(15);
        urlInput.setSingleLine(true);
        urlInput.setBackground(rounded(CARD, 12));
        urlInput.setPadding(dp(14), dp(10), dp(14), dp(10));
        root.addView(urlInput);

        modeGroup = new RadioGroup(this);
        modeGroup.setOrientation(RadioGroup.HORIZONTAL);
        LinearLayout.LayoutParams rgLp = new LinearLayout.LayoutParams(-1, -2);
        rgLp.setMargins(0, dp(10), 0, 0);
        modeGroup.setLayoutParams(rgLp);
        RadioButton rbVideo = radio("فيديو", true);
        RadioButton rbAudio = radio("صوت MP3", false);
        RadioButton rbImage = radio("صورة", false);
        modeGroup.addView(rbVideo);
        modeGroup.addView(rbAudio);
        modeGroup.addView(rbImage);
        root.addView(modeGroup);

        LinearLayout optsRow = new LinearLayout(this);
        optsRow.setOrientation(LinearLayout.HORIZONTAL);
        optsRow.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams orLp = new LinearLayout.LayoutParams(-1, -2);
        orLp.setMargins(0, dp(8), 0, 0);
        optsRow.setLayoutParams(orLp);

        qualitySpinner = new Spinner(this);
        String[] qualities = {"أعلى جودة", "2160p", "1440p", "1080p", "720p", "480p", "360p"};
        ArrayAdapter<String> qAdapter = new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, qualities);
        qualitySpinner.setAdapter(qAdapter);
        optsRow.addView(qualitySpinner, new LinearLayout.LayoutParams(0, -2, 1f));

        playlistBox = new CheckBox(this);
        playlistBox.setText("قائمة تشغيل كاملة");
        playlistBox.setTextColor(TXT);
        playlistBox.setTextSize(14);
        optsRow.addView(playlistBox);
        root.addView(optsRow);

        modeGroup.setOnCheckedChangeListener((group, checkedId) -> {
            boolean video = checkedId == rbVideo.getId();
            boolean image = checkedId == rbImage.getId();
            qualitySpinner.setVisibility(video ? View.VISIBLE : View.GONE);
            playlistBox.setVisibility(image ? View.GONE : View.VISIBLE);
        });

        downloadBtn = new Button(this);
        downloadBtn.setText("تحميل");
        downloadBtn.setTextColor(Color.WHITE);
        downloadBtn.setTextSize(16);
        downloadBtn.setAllCaps(false);
        downloadBtn.setBackground(rounded(ACCENT, 12));
        downloadBtn.setEnabled(false);
        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(-1, dp(50));
        btnLp.setMargins(0, dp(12), 0, dp(4));
        downloadBtn.setLayoutParams(btnLp);
        downloadBtn.setOnClickListener(v -> startDownload());
        root.addView(downloadBtn);

        engineStatus = label("جاري تجهيز المحرك...", 13, TXT_DIM);
        LinearLayout.LayoutParams esLp = new LinearLayout.LayoutParams(-1, -2);
        esLp.setMargins(0, dp(6), 0, dp(6));
        engineStatus.setLayoutParams(esLp);
        root.addView(engineStatus);

        taskList = new ListView(this);
        taskList.setDivider(null);
        taskList.setDividerHeight(dp(8));
        adapter = new TaskAdapter();
        taskList.setAdapter(adapter);
        root.addView(taskList, new LinearLayout.LayoutParams(-1, 0, 1f));
    }

    private RadioButton radio(String text, boolean checked) {
        RadioButton rb = new RadioButton(this);
        rb.setText(text);
        rb.setTextColor(TXT);
        rb.setTextSize(14);
        rb.setChecked(checked);
        rb.setId(View.generateViewId());
        return rb;
    }

    // ---------------- engine ----------------

    private void initEngine() {
        new Thread(() -> {
            String msg;
            try {
                YoutubeDL.getInstance().init(getApplicationContext());
                FFmpeg.getInstance().init(getApplicationContext());
                engineReady = true;
                msg = "جاهز ✅";
            } catch (Throwable t) {
                msg = "فشل تجهيز المحرك: " + t.getMessage();
            }
            String finalMsg = msg;
            ui.post(() -> {
                engineStatus.setText(finalMsg);
                downloadBtn.setEnabled(engineReady);
            });
            if (engineReady) {
                // best effort: pull the latest yt-dlp in the background
                try {
                    YoutubeDL.getInstance().updateYoutubeDL(getApplicationContext(), YoutubeDL.UpdateChannel._STABLE);
                    ui.post(() -> engineStatus.setText("جاهز ✅ (yt-dlp محدّث)"));
                } catch (Throwable ignored) { }
            }
        }, "engine-init").start();
    }

    private synchronized void acquireWakeLock() {
        if (wakeLock == null) {
            PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mediadownloader:dl");
            wakeLock.setReferenceCounted(false);
        }
        if (!wakeLock.isHeld()) wakeLock.acquire(12 * 60 * 60 * 1000L);
    }

    private synchronized void releaseWakeLock() {
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
    }

    // ---------------- downloads ----------------

    static class Task {
        String id = UUID.randomUUID().toString();
        String url;
        String mode;            // video | audio | image
        String display;
        int progress = 0;
        long eta = -1;
        String status = "في الانتظار";
        int statusColor = TXT_DIM;
        boolean running = false;
        boolean done = false;
        Uri resultUri;
        String errorLine;
    }

    private final List<Task> tasks = new ArrayList<>();

    private void startDownload() {
        if (!engineReady) return;
        String url = urlInput.getText().toString().trim();
        if (TextUtils.isEmpty(url) || !url.startsWith("http")) {
            toast("اكتب رابط صحيح الأول");
            return;
        }
        int checked = modeGroup.getCheckedRadioButtonId();
        RadioButton rb = findViewById(checked);
        String modeText = rb.getText().toString();
        String mode = modeText.contains("صوت") ? "audio" : (modeText.contains("صورة") ? "image" : "video");

        String q = (String) qualitySpinner.getSelectedItem();
        Task t = new Task();
        t.url = url;
        t.mode = mode;
        t.display = url;
        tasks.add(0, t);
        adapter.notifyDataSetChanged();

        boolean playlist = playlistBox.isChecked() && !"image".equals(mode);
        int height = parseHeight(q);
        new Thread(() -> runTask(t, height, playlist), "dl-" + t.id).start();
    }

    private int parseHeight(String q) {
        if (q == null || !q.contains("p")) return -1;
        try { return Integer.parseInt(q.replace("p", "")); } catch (Exception e) { return -1; }
    }

    private File outDir(String mode) {
        File dir = new File(getExternalFilesDir(null), "downloads/" + mode);
        //noinspection ResultOfMethodCallIgnored
        dir.mkdirs();
        return dir;
    }

    private void runTask(Task t, int height, boolean playlist) {
        acquireWakeLock();
        update(t, tt -> { tt.running = true; tt.status = "بيحمل..."; tt.statusColor = TXT; });
        try {
            if ("image".equals(t.mode)) {
                downloadImage(t);
            } else {
                runYtDlp(t, height, playlist);
            }
        } catch (InterruptedException e) {
            update(t, tt -> { tt.status = "اتلغى"; tt.statusColor = TXT_DIM; });
        } catch (YoutubeDL.CanceledException e) {
            update(t, tt -> { tt.status = "اتلغى"; tt.statusColor = TXT_DIM; });
        } catch (Throwable e) {
            String msg = e.getMessage();
            if (msg != null && t.errorLine != null) msg = t.errorLine;
            if (msg == null) msg = e.getClass().getSimpleName();
            String finalMsg = msg;
            update(t, tt -> { tt.status = "خطأ: " + finalMsg; tt.statusColor = RED; });
        } finally {
            update(t, tt -> tt.running = false);
            boolean anyRunning = false;
            for (Task x : tasks) anyRunning |= x.running;
            if (!anyRunning) releaseWakeLock();
        }
    }

    private void runYtDlp(Task t, int height, boolean playlist) throws Exception {
        File dir = outDir(t.mode);
        long before = System.currentTimeMillis() - 2000;

        YoutubeDLRequest req = new YoutubeDLRequest(t.url);
        req.addOption("--no-mtime");
        req.addOption("--retries", 5);
        req.addOption("--socket-timeout", "20");
        if (playlist) {
            req.addOption("--yes-playlist");
            req.addOption("-o", dir.getAbsolutePath() + "/%(playlist_title,playlist_id|list)s/%(playlist_index&{} - |)s%(title).80s [%(id)s].%(ext)s");
        } else {
            req.addOption("--no-playlist");
            req.addOption("-o", dir.getAbsolutePath() + "/%(title).80s [%(id)s].%(ext)s");
        }
        if ("audio".equals(t.mode)) {
            req.addOption("-f", "ba/b");
            req.addOption("-x");
            req.addOption("--audio-format", "mp3");
            req.addOption("--audio-quality", "0");
        } else {
            if (height > 0) {
                req.addOption("-f", "bv*[height<=" + height + "]+ba/b[height<=" + height + "]/bv*+ba/b");
            } else {
                req.addOption("-f", "bv*+ba/b");
            }
            req.addOption("--merge-output-format", "mp4");
        }

        YoutubeDL.getInstance().execute(req, t.id, (progress, etaInSeconds, line) -> {
            if (progress != null && progress >= 0) {
                update(t, tt -> {
                    tt.progress = Math.min(100, (int) (float) progress);
                    tt.eta = etaInSeconds == null ? -1 : etaInSeconds;
                    tt.status = "بيحمل... " + tt.progress + "%";
                    tt.statusColor = TXT;
                });
            }
            if (line != null && (line.startsWith("ERROR:") || line.contains(": ERROR:"))) {
                t.errorLine = line.replace("ERROR:", "").trim();
            }
            return null;
        });

        publishNewFiles(t, dir, before);
        update(t, tt -> {
            tt.done = true;
            tt.progress = 100;
            tt.status = "تم ✅ — في مجلد Download/media-downloader";
            tt.statusColor = GREEN;
        });
    }

    private void downloadImage(Task t) throws Exception {
        File dir = outDir("image");
        HttpURLConnection conn = (HttpURLConnection) new URL(t.url).openConnection();
        conn.setInstanceFollowRedirects(true);
        conn.setConnectTimeout(20000);
        conn.setReadTimeout(30000);
        conn.setRequestProperty("User-Agent", "Mozilla/5.0 (MediaDownloader)");
        conn.connect();
        try {
            int code = conn.getResponseCode();
            if (code >= 400) throw new Exception("HTTP " + code);
            String ctype = conn.getContentType();
            if (ctype == null || !ctype.startsWith("image/")) {
                throw new Exception("الرابط ده مش صورة مباشرة (" + (ctype == null ? "?" : ctype) + ")");
            }
            String name = fileNameFromUrl(conn.getURL().toString());
            if (!name.contains(".")) {
                String ext = MimeTypeMap.getSingleton().getExtensionFromMimeType(ctype);
                name = name + "." + (ext == null ? "jpg" : ext);
            }
            File dest = uniqueFile(dir, name);
            int total = conn.getContentLength();
            try (InputStream is = conn.getInputStream(); OutputStream os = new FileOutputStream(dest)) {
                byte[] buf = new byte[65536];
                int n; long got = 0;
                while ((n = is.read(buf)) != -1) {
                    os.write(buf, 0, n);
                    got += n;
                    if (total > 0) {
                        int p = (int) (got * 100 / total);
                        update(t, tt -> { tt.progress = p; tt.status = "بيحمل... " + p + "%"; });
                    }
                }
            }
            Uri uri = publishToDownloads(dest, "image");
            t.resultUri = uri;
            update(t, tt -> {
                tt.done = true;
                tt.progress = 100;
                tt.display = dest.getName();
                tt.status = "تم ✅ — في مجلد Download/media-downloader";
                tt.statusColor = GREEN;
            });
        } finally {
            conn.disconnect();
        }
    }

    private void publishNewFiles(Task t, File dir, long sinceMillis) throws Exception {
        List<File> fresh = new ArrayList<>();
        collectFresh(dir, sinceMillis, fresh);
        if (fresh.isEmpty()) throw new Exception("مفيش ملف نزل — الموقع ممكن يكون رافض التحميل");
        Uri last = null;
        for (File f : fresh) {
            last = publishToDownloads(f, t.mode);
            t.display = f.getName();
        }
        t.resultUri = last;
    }

    private void collectFresh(File dir, long since, List<File> out) {
        File[] files = dir.listFiles();
        if (files == null) return;
        for (File f : files) {
            if (f.isDirectory()) {
                collectFresh(f, since, out);
            } else if (f.lastModified() >= since
                    && !f.getName().endsWith(".part")
                    && !f.getName().endsWith(".ytdl")) {
                out.add(f);
            }
        }
    }

    private Uri publishToDownloads(File src, String subdir) throws Exception {
        String mime = guessMime(src.getName());
        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues v = new ContentValues();
            v.put(MediaStore.Downloads.DISPLAY_NAME, src.getName());
            v.put(MediaStore.Downloads.MIME_TYPE, mime);
            v.put(MediaStore.Downloads.RELATIVE_PATH,
                    Environment.DIRECTORY_DOWNLOADS + "/media-downloader/" + subdir);
            ContentResolver r = getContentResolver();
            Uri uri = r.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
            if (uri == null) throw new Exception("تعذر حفظ الملف في Downloads");
            try (OutputStream os = r.openOutputStream(uri);
                 InputStream is = new FileInputStream(src)) {
                byte[] buf = new byte[262144];
                int n;
                while ((n = is.read(buf)) != -1) os.write(buf, 0, n);
            }
            return uri;
        } else {
            File pub = new File(Environment.getExternalStoragePublicDirectory(
                    Environment.DIRECTORY_DOWNLOADS), "media-downloader/" + subdir);
            //noinspection ResultOfMethodCallIgnored
            pub.mkdirs();
            File dest = uniqueFile(pub, src.getName());
            try (InputStream is = new FileInputStream(src); OutputStream os = new FileOutputStream(dest)) {
                byte[] buf = new byte[262144];
                int n;
                while ((n = is.read(buf)) != -1) os.write(buf, 0, n);
            }
            MediaScannerConnection.scanFile(this,
                    new String[]{dest.getAbsolutePath()}, null, null);
            return Uri.fromFile(dest);
        }
    }

    private String guessMime(String name) {
        String ext = name.contains(".") ? name.substring(name.lastIndexOf('.') + 1) : "";
        String mime = MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext.toLowerCase(Locale.ROOT));
        return mime == null ? "application/octet-stream" : mime;
    }

    private String fileNameFromUrl(String url) {
        String clean = url.split("[?#]")[0];
        String name = clean.substring(clean.lastIndexOf('/') + 1);
        try { name = Uri.decode(name); } catch (Exception ignored) { }
        if (TextUtils.isEmpty(name)) name = "image";
        return name.replaceAll("[\\\\/:*?\"<>|]+", "_");
    }

    private File uniqueFile(File dir, String name) {
        File f = new File(dir, name);
        if (!f.exists()) return f;
        String base = name;
        String ext = "";
        int dot = name.lastIndexOf('.');
        if (dot > 0) { base = name.substring(0, dot); ext = name.substring(dot); }
        int i = 1;
        while (f.exists()) f = new File(dir, base + " (" + (i++) + ")" + ext);
        return f;
    }

    // ---------------- task list ----------------

    interface TaskPatch { void apply(Task t); }

    private void update(Task t, TaskPatch patch) {
        ui.post(() -> {
            patch.apply(t);
            adapter.notifyDataSetChanged();
        });
    }

    private void toast(String s) {
        ui.post(() -> Toast.makeText(this, s, Toast.LENGTH_SHORT).show());
    }

    class TaskAdapter extends BaseAdapter {
        @Override public int getCount() { return tasks.size(); }
        @Override public Object getItem(int i) { return tasks.get(i); }
        @Override public long getItemId(int i) { return i; }

        @Override
        public View getView(int i, View convert, ViewGroup parent) {
            Task t = tasks.get(i);
            LinearLayout card = new LinearLayout(MainActivity.this);
            card.setOrientation(LinearLayout.VERTICAL);
            card.setBackground(rounded(CARD, 12));
            card.setPadding(dp(12), dp(10), dp(12), dp(10));

            TextView title = label(t.display, 14, TXT);
            title.setMaxLines(1);
            title.setEllipsize(TextUtils.TruncateAt.MIDDLE);
            card.addView(title);

            ProgressBar bar = new ProgressBar(MainActivity.this, null,
                    android.R.attr.progressBarStyleHorizontal);
            bar.setMax(100);
            bar.setProgress(t.progress);
            card.addView(bar, new LinearLayout.LayoutParams(-1, -2));

            LinearLayout row = new LinearLayout(MainActivity.this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            row.setGravity(Gravity.CENTER_VERTICAL);
            TextView st = label(t.status, 12, t.statusColor);
            row.addView(st, new LinearLayout.LayoutParams(0, -2, 1f));

            if (t.running) {
                Button cancel = new Button(MainActivity.this);
                cancel.setText("إلغاء");
                cancel.setTextSize(12);
                cancel.setAllCaps(false);
                cancel.setOnClickListener(v -> {
                    try { YoutubeDL.getInstance().destroyProcessById(t.id); } catch (Throwable ignored) { }
                });
                row.addView(cancel);
            } else if (t.done && t.resultUri != null) {
                Button open = new Button(MainActivity.this);
                open.setText("فتح");
                open.setTextSize(12);
                open.setAllCaps(false);
                open.setOnClickListener(v -> {
                    try {
                        Intent view = new Intent(Intent.ACTION_VIEW);
                        view.setDataAndType(t.resultUri, "*/*");
                        view.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
                        startActivity(Intent.createChooser(view, "افتح بـ"));
                    } catch (Throwable e) {
                        toast("افتحه من تطبيق الملفات");
                    }
                });
                row.addView(open);
            }
            card.addView(row);

            LinearLayout wrap = new LinearLayout(MainActivity.this);
            wrap.setPadding(0, 0, 0, dp(8));
            wrap.addView(card, new LinearLayout.LayoutParams(-1, -2));
            return wrap;
        }
    }
}
