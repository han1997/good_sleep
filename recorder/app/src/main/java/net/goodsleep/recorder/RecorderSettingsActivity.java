package net.goodsleep.recorder;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.PowerManager;
import android.provider.Settings;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

/** Native settings for recording: placement tips, battery exemption, WebDAV upload. */
public class RecorderSettingsActivity extends Activity {
    private static final int BG = 0xFF0D0C0A;
    private static final int SURFACE = 0xFF16140F;
    private static final int LINE = 0xFF2A261F;
    private static final int FG = 0xFFEDE7DB;
    private static final int MUTED = 0xFF8F8779;
    private static final int ACCENT = 0xFFD8A253;

    private EditText urlField;
    private EditText userField;
    private EditText passField;
    private CheckBox uploadBox;
    private CheckBox deleteBox;
    private EditText nasField;
    private CheckBox readNasBox;
    private TextView testView;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        setContentView(buildUi());
        loadPrefs();
    }

    @Override
    protected void onPause() {
        super.onPause();
        savePrefs();
    }

    private View buildUi() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(22), dp(28), dp(22), dp(40));
        scroll.addView(root);

        TextView kicker = text("GOOD_SLEEP  /  RECORDING", 10, MUTED);
        kicker.setTypeface(Typeface.MONOSPACE, Typeface.NORMAL);
        kicker.setLetterSpacing(0.12f);
        root.addView(kicker);

        TextView title = text("录音、上传与 NAS 设置", 28, FG);
        title.setTypeface(title.getTypeface(), Typeface.BOLD);
        LinearLayout.LayoutParams tp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        tp.topMargin = dp(2);
        root.addView(title, tp);

        TextView lede = text("录音在本机完成；可自动上传到 NAS，并直接读取 NAS 上已分析的夜晚（报告、核验、回放）。", 12, MUTED);
        lede.setLineSpacing(dp(3), 1f);
        root.addView(lede, wide(dp(10)));

        sectionLabel(root, "放置");
        LinearLayout setup = card(root);
        check("手机放在硬台面，离头一臂", setup);
        check("屏幕朝上，底部麦克风朝向你", setup);
        check("插电 · 飞行模式 · 勿扰 · 关闭省电", setup);

        Button battery = button("关闭电池优化", false);
        battery.setOnClickListener(v -> requestBatteryExemption());
        setup.addView(battery, wide(dp(14)));

        sectionLabel(root, "上传到 NAS（可选）");
        LinearLayout up = card(root);
        TextView upHint = text("边录边传；失败时会自动重试，不影响本地录音。", 12, MUTED);
        upHint.setLineSpacing(dp(3), 1f);
        up.addView(upHint);

        urlField = editText("WebDAV 地址，例如 http://192.168.10.4:5005/sleep",
                InputType.TYPE_TEXT_VARIATION_URI, up);
        userField = editText("用户名", InputType.TYPE_CLASS_TEXT, up);
        passField = editText("密码", InputType.TYPE_CLASS_TEXT
                | InputType.TYPE_TEXT_VARIATION_PASSWORD, up);

        uploadBox = check("录音时自动上传", up);
        deleteBox = check("上传成功后删本地", up);

        Button test = button("保存并测试连接", false);
        test.setOnClickListener(v -> saveAndTest());
        up.addView(test, wide(dp(12)));

        testView = text("", 12, MUTED);
        testView.setLineSpacing(dp(3), 1f);
        up.addView(testView, wide(dp(4)));

        sectionLabel(root, "读取 NAS 上的夜晚（可选）");
        LinearLayout rd = card(root);
        TextView rdHint = text("App 会直接读取 NAS 上已分析的夜晚；核验标签写回 NAS 的 labels.csv。手机需与 NAS 在同一 WiFi。", 12, MUTED);
        rdHint.setLineSpacing(dp(3), 1f);
        rd.addView(rdHint);

        readNasBox = check("在 App 里读取 NAS 上的夜晚", rd);
        readNasBox.setChecked(true);
        nasField = editText("NAS App 地址，留空按 WebDAV 主机推断 :8099",
                InputType.TYPE_TEXT_VARIATION_URI, rd);

        TextView footer = text("只记录声音。呼吸暂停相关结论仅作个人观察，不是诊断。", 10, MUTED);
        footer.setLineSpacing(dp(2), 1f);
        root.addView(footer, wide(dp(20)));
        return scroll;
    }

    private TextView text(String value, int sizeSp, int color) {
        TextView t = new TextView(this);
        t.setText(value);
        t.setTextSize(sizeSp);
        t.setTextColor(color);
        return t;
    }

    private LinearLayout card(LinearLayout parent) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(18), dp(16), dp(18), dp(16));
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(SURFACE);
        bg.setCornerRadius(dp(8));
        bg.setStroke(dp(1), LINE);
        box.setBackground(bg);
        parent.addView(box, wide(dp(14)));
        return box;
    }

    private void sectionLabel(LinearLayout parent, String label) {
        TextView t = text(label, 11, MUTED);
        t.setLetterSpacing(0.14f);
        parent.addView(t, wide(dp(26)));
    }

    private Button button(String label, boolean primary) {
        Button b = new Button(this);
        b.setText(label);
        b.setTextSize(15);
        b.setAllCaps(false);
        b.setTypeface(b.getTypeface(), Typeface.BOLD);
        b.setTextColor(primary ? BG : FG);
        b.setStateListAnimator(null);
        GradientDrawable bg = new GradientDrawable();
        bg.setCornerRadius(dp(5));
        if (primary) {
            bg.setColor(ACCENT);
        } else {
            bg.setColor(SURFACE);
            bg.setStroke(dp(1), LINE);
        }
        b.setBackground(bg);
        b.setMinHeight(dp(48));
        b.setPadding(dp(14), dp(12), dp(14), dp(12));
        return b;
    }

    private CheckBox check(String label, LinearLayout parent) {
        CheckBox c = new CheckBox(this);
        c.setText(label);
        c.setTextSize(13);
        c.setTextColor(FG);
        c.setButtonTintList(new android.content.res.ColorStateList(
                new int[][]{{android.R.attr.state_checked}, {}},
                new int[]{ACCENT, MUTED}));
        parent.addView(c, wide(dp(8)));
        return c;
    }

    private LinearLayout.LayoutParams wide(int topMargin) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = topMargin;
        return p;
    }

    private EditText editText(String hint, int type, LinearLayout parent) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setInputType(type);
        e.setTextSize(13);
        e.setTextColor(FG);
        e.setHintTextColor(MUTED);
        e.setSingleLine(true);
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(8);
        parent.addView(e, p);
        return e;
    }

    private int dp(int v) {
        return Math.round(getResources().getDisplayMetrics().density * v);
    }

    private void loadPrefs() {
        Prefs p = Prefs.load(this);
        urlField.setText(p.url);
        userField.setText(p.user);
        passField.setText(p.pass);
        uploadBox.setChecked(p.upload);
        deleteBox.setChecked(p.deleteAfterUpload);
        readNasBox.setChecked(p.readNas);
        nasField.setText(p.nasUrl);
    }

    private void savePrefs() {
        if (urlField == null) return;
        Prefs.save(this, urlField.getText().toString(), userField.getText().toString(),
                passField.getText().toString(), uploadBox.isChecked(), deleteBox.isChecked(),
                nasField == null ? "" : nasField.getText().toString(),
                readNasBox == null || readNasBox.isChecked());
    }

    private void saveAndTest() {
        savePrefs();
        final String url = urlField.getText().toString().trim();
        final String user = userField.getText().toString();
        final String pass = passField.getText().toString();
        final String nasBase = Prefs.load(this).effectiveNasBase();
        if (url.isEmpty() && nasBase.isEmpty()) {
            testView.setText("先填 WebDAV 地址或 NAS App 地址");
            return;
        }
        testView.setText("测试中…");
        new Thread(() -> {
            String webdavMsg;
            if (url.isEmpty()) {
                webdavMsg = "未填 WebDAV";
            } else {
                try {
                    WebDavClient.Response r = new WebDavClient(url, user, pass).propfind();
                    webdavMsg = (r.code == 207 || r.code == 200)
                            ? "WebDAV 正常 (" + r.code + ")"
                            : "WebDAV 返回 " + r.code + "（401=账号或密码错误，404=路径不对）";
                } catch (Exception e) {
                    webdavMsg = "WebDAV 连接失败：" + e.getClass().getSimpleName();
                }
            }
            String nasMsg;
            if (nasBase.isEmpty()) {
                nasMsg = "未开启读取 NAS";
            } else {
                try {
                    NasClient.Res r = NasClient.request(nasBase, "GET", "/api/ping", null);
                    if (r.code == 200 && r.body != null && r.body.contains("\"ok\":true")) {
                        nasMsg = "NAS App 正常（" + nasBase + "）";
                    } else {
                        nasMsg = "NAS App 返回 " + r.code + "（新版 watch.py 是否已部署？）";
                    }
                } catch (Exception e) {
                    nasMsg = "NAS App 连接失败：" + e.getClass().getSimpleName()
                            + "（地址 " + nasBase + "）";
                }
            }
            final String out = webdavMsg + "\n" + nasMsg;
            runOnUiThread(() -> testView.setText(out));
        }, "nas-test").start();
    }

    private void requestBatteryExemption() {
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        if (pm.isIgnoringBatteryOptimizations(getPackageName())) {
            testView.setText("电池优化已关闭");
            return;
        }
        Intent i = new Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS);
        i.setData(Uri.parse("package:" + getPackageName()));
        try {
            startActivity(i);
        } catch (Exception e) {
            startActivity(new Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS));
        }
    }
}
