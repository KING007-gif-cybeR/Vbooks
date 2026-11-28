package com.timbuktu.books;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;

/** Shows the Timbuktu Books website. The address is asked for on first launch. */
public class MainActivity extends Activity {
    private static final String KEY_URL = "site_url";
    private WebView web;
    private SharedPreferences prefs;
    private AlertDialog dialog;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getPreferences(MODE_PRIVATE);
        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri target = request.getUrl();
                String home = Uri.parse(prefs.getString(KEY_URL, "")).getHost();
                if (home != null && home.equalsIgnoreCase(target.getHost())) return false;
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, target));
                } catch (ActivityNotFoundException ignored) {
                }
                return true;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) showLoadError();
            }
        });
        setContentView(web);

        String url = prefs.getString(KEY_URL, null);
        if (url == null) askForAddress();
        else web.loadUrl(url);
    }

    private void askForAddress() {
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint("your-site.onrender.com");
        show(new AlertDialog.Builder(this)
                .setTitle("Website address")
                .setView(input)
                .setCancelable(false)
                .setPositiveButton("Open", (d, which) -> {
                    String text = input.getText().toString().trim()
                            .replaceFirst("(?i)^https?://", "");
                    String url = "https://" + text;
                    if (text.isEmpty() || Uri.parse(url).getHost() == null) {
                        askForAddress();
                        return;
                    }
                    prefs.edit().putString(KEY_URL, url).apply();
                    web.loadUrl(url);
                }));
    }

    private void showLoadError() {
        if (dialog != null && dialog.isShowing()) return;
        show(new AlertDialog.Builder(this)
                .setTitle("Could not open the site")
                .setMessage("Check your internet connection and the website address.")
                .setCancelable(false)
                .setPositiveButton("Retry", (d, which) -> web.loadUrl(prefs.getString(KEY_URL, "")))
                .setNegativeButton("Change address", (d, which) -> askForAddress()));
    }

    private void show(AlertDialog.Builder builder) {
        if (!isFinishing()) dialog = builder.show();
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
