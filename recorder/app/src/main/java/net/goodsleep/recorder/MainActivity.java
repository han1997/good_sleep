package net.goodsleep.recorder;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.ViewGroup;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.TextView;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

/**
 * Hosts the v2 App UI (analyze/sleepaudio/appui, bundled as APK assets) in a
 * WebView. Everything that touches the microphone stays native: the page is
 * served over loopback by LocalServer, /api/* is answered by the on-device
 * Python analyzer (app_local.py), and window.GSApp bridges to RecorderService
 * and NightAnalyzer.
 */
public class MainActivity extends Activity {
    private static final int BG = 0xFF0D0C0A;
    private static final int REQ_RECORD = 7;

    private WebView web;
    private LocalServer server;
    private AppBridge bridge;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);

        // Personal build: keep WebView devtools on so the App can be inspected
        // with chrome://inspect (or adb forward) while tuning on device.
        WebView.setWebContentsDebuggingEnabled(true);
        web = new WebView(this);
        web.setBackgroundColor(BG);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleUrl(request.getUrl().toString());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                return handleUrl(url);
            }
        });
        web.setWebChromeClient(new WebChromeClient());

        bridge = new AppBridge(this);
        web.addJavascriptInterface(bridge, "GSApp");

        File nights = new File(getExternalFilesDir(null), "nights");
        if (!nights.exists() && !nights.mkdirs()) {
            android.util.Log.w("goodslee", "cannot create nights dir " + nights);
        }
        try {
            server = new LocalServer(nights, getAssets(), (method, target, ctype, body) ->
                    NightAnalyzer.localApi(getApplicationContext(), nights, method, target, ctype, body));
            int port = server.start();
            web.loadUrl("http://127.0.0.1:" + port + "/app/#/tonight");
        } catch (Exception e) {
            TextView t = new TextView(this);
            t.setText("本地服务启动失败：" + e.getMessage());
            t.setTextColor(0xFFEDE7DB);
            t.setBackgroundColor(BG);
            t.setPadding(64, 220, 64, 0);
            setContentView(t);
            return;
        }
        setContentView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        handleDeepLink(getIntent());
    }

    /** Loopback stays inside the App; any external link opens the browser. */
    private boolean handleUrl(String url) {
        if (url == null) return false;
        if (url.startsWith("http://127.0.0.1:")) return false;
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (Exception ignored) {
        }
        return true;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleDeepLink(intent);
    }

    private void handleDeepLink(Intent intent) {
        if (intent == null || web == null) return;
        final String analyze = intent.getStringExtra("analyze_dir");
        if (analyze != null && !analyze.isEmpty()) {
            intent.removeExtra("analyze_dir");
            web.postDelayed(() -> bridge.analyzePath(analyze), 900);
            return;
        }
        String dir = intent.getStringExtra("session_dir");
        if (dir != null && !dir.isEmpty()) {
            intent.removeExtra("session_dir");
            web.postDelayed(() -> web.evaluateJavascript("location.hash='#/report'", null), 900);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) {
            web.onResume();
            web.evaluateJavascript("window.GSAppNative && window.GSAppNative.resume()", null);
        }
    }

    @Override
    protected void onPause() {
        // Keep the WebView running while the screen is off so the tonight card
        // still reflects the recording when the user comes back.
        super.onPause();
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (server != null) server.stop();
        super.onDestroy();
    }

    /** Called from the bridge (main thread) when mic permission is missing. */
    void requestRecorderPermissions() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) {
            bridge.beginRecording();
            return;
        }
        List<String> want = new ArrayList<>();
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            want.add(Manifest.permission.RECORD_AUDIO);
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            want.add(Manifest.permission.POST_NOTIFICATIONS);
        }
        if (want.isEmpty()) {
            if (bridge != null) bridge.beginRecording();
            return;
        }
        requestPermissions(want.toArray(new String[0]), REQ_RECORD);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode != REQ_RECORD) return;
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            if (bridge != null) bridge.beginRecording();
        } else {
            if (bridge != null) bridge.toast("没有麦克风权限，无法录音");
            if (web != null) {
                web.evaluateJavascript("window.GSAppNative && window.GSAppNative.denied()", null);
            }
        }
    }
}
