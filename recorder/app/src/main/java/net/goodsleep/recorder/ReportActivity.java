package net.goodsleep.recorder;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.view.ViewGroup;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.TextView;

import java.io.File;

/** Shows a session's report.html, served over loopback so clips can seek. */
public class ReportActivity extends Activity {
    public static final String EXTRA_SESSION = "session_dir";

    private LocalServer server;
    private WebView web;

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        String dir = getIntent().getStringExtra(EXTRA_SESSION);
        if (dir == null) {
            finish();
            return;
        }
        File session = new File(dir);
        File report = new File(session, "report/report.html");
        if (!report.isFile()) {
            TextView t = new TextView(this);
            t.setText("还没有报告：先回到主界面点“分析这一晚”。");
            t.setTextColor(Color.GRAY);
            t.setTextSize(16);
            t.setPadding(48, 96, 48, 0);
            setContentView(t);
            return;
        }

        // Personal build: leave devtools on so playback/rendering can be
        // inspected with chrome://inspect over adb.
        WebView.setWebContentsDebuggingEnabled(true);
        WebView web = new WebView(this);
        this.web = web;
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        web.setBackgroundColor(Color.parseColor("#12100e"));
        web.setWebViewClient(new WebViewClient());

        FrameLayout root = new FrameLayout(this);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        ProgressBar bar = new ProgressBar(this);
        FrameLayout.LayoutParams bp = new FrameLayout.LayoutParams(96, 96);
        bp.gravity = android.view.Gravity.CENTER;
        root.addView(bar, bp);
        setContentView(root);
        web.setWebChromeClient(new android.webkit.WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                bar.setVisibility(newProgress >= 100 ? android.view.View.GONE : android.view.View.VISIBLE);
            }
        });

        try {
            server = new LocalServer(session);
            int port = server.start();
            web.loadUrl("http://127.0.0.1:" + port + "/report/report.html");
        } catch (Exception e) {
            setContentView(new TextView(this) {{ setText("报告服务启动失败：" + e.getMessage()); }});
        }
    }

    @Override
    protected void onDestroy() {
        if (server != null) server.stop();
        super.onDestroy();
    }
}
