package fr.hover.app;

import android.annotation.SuppressLint;
import android.graphics.Color;
import android.view.View;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONObject;

/** « Mes PC » et ses animations : une page livrée avec l'application, posée par-dessus celle du PC. Elle ne va jamais sur le réseau. */
@SuppressLint({"SetJavaScriptEnabled", "ViewConstructor"})
final class Threshold {
    interface Host {
        void picked(int slot);
        void edit(int slot);
        void add();
        void reveal(boolean direct);   // la page du PC peut lancer l'arrivée de ses fenêtres
        void done();
        void haptic();
    }

    private static final String HOME = "https://hover.invalid/";   // adresse qui n'existe pas : tout vient des fichiers de l'application
    final WebView view;
    private final MainActivity app;
    private final Host host;
    private final List<String> later = new ArrayList<>();   // demandes faites avant que la page soit prête
    private boolean ready = false;
    private volatile boolean covering = false;

    Threshold(MainActivity app, Host host) {
        this.app = app;
        this.host = host;
        view = new WebView(app);
        view.setBackgroundColor(Color.TRANSPARENT);
        view.setVisibility(View.GONE);
        view.setOverScrollMode(View.OVER_SCROLL_NEVER);
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.addJavascriptInterface(new Pont(), "Pont");
        view.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return true;
            }

            @Override
            public WebResourceResponse shouldInterceptRequest(WebView v, WebResourceRequest r) {
                return file(r.getUrl().toString());
            }
        });
        view.loadUrl(HOME + "seuil.html");
    }

    private WebResourceResponse file(String url) {
        String name = url.startsWith(HOME) ? url.substring(HOME.length()) : "";
        String type = name.endsWith(".html") ? "text/html" : name.endsWith(".js") ? "text/javascript" : name.endsWith(".css") ? "text/css" : name.endsWith(".woff2") ? "font/woff2" : null;
        Map<String, String> h = new HashMap<>();
        h.put("Cache-Control", "no-store");   // une mise à jour de l'application doit se voir tout de suite
        try {
            if (type != null && name.matches("[a-z0-9]+\\.[a-z0-9]+")) return new WebResourceResponse(type, type.startsWith("font") ? null : "utf-8", 200, "OK", h, app.getAssets().open(name));
        } catch (IOException e) {
            // fichier absent : réponse vide
        }
        return new WebResourceResponse("text/plain", "utf-8", 404, "Absent", h, new ByteArrayInputStream(new byte[0]));
    }

    /** Vrai tant que « Mes PC » ou une animation cache la page du PC. */
    boolean covering() {
        return covering;
    }

    boolean ready() {
        return ready;
    }

    /** Animation d'ouverture, vers ce PC, ou vers la liste si slot vaut -1. */
    void launch(String look, JSONArray pcs, int slot) {
        show();
        call("Seuil.launch(" + JSONObject.quote(look) + "," + cards(pcs) + "," + (slot < 0 ? "null" : slot) + ")");
    }

    void list(String look, JSONArray pcs, String text) {
        show();
        call("Seuil.list(" + JSONObject.quote(look) + "," + cards(pcs) + "," + quote(text) + ")");
    }

    void fail(String text) {
        call("Seuil.fail(" + quote(text) + ")");
    }

    void up(int slot, boolean on) {
        call("Seuil.up(" + slot + "," + on + ")");
    }

    /** L'accueil du PC est prêt dessous ; rects : place de ses fenêtres, plain : simple fondu. */
    void arrive(JSONArray rects, boolean plain) {
        call("Seuil.arrive(" + rects + "," + plain + ")");
    }

    void hide() {
        covering = false;
        view.setVisibility(View.GONE);
        view.onPause();
    }

    private void show() {
        covering = true;
        view.onResume();
        view.setVisibility(View.VISIBLE);
    }

    private static String quote(String s) {
        return s == null ? "null" : JSONObject.quote(s);
    }

    /** Seuls le nom et la place des PC sont donnés à la page. */
    private static String cards(JSONArray pcs) {
        StringBuilder b = new StringBuilder("[");
        for (int i = 0; i < pcs.length(); i++) {
            JSONObject o = pcs.optJSONObject(i);
            b.append(i > 0 ? "," : "").append("{\"slot\":").append(o.optInt("slot")).append(",\"name\":").append(JSONObject.quote(o.optString("name"))).append(",\"up\":null}");
        }
        return b.append("]").toString();
    }

    private void call(String js) {
        if (ready) view.evaluateJavascript(js, null);
        else later.add(js);
    }

    private void ui(Runnable r) {
        app.runOnUiThread(() -> { if (!app.isDestroyed()) r.run(); });
    }

    private class Pont {
        @JavascriptInterface
        public void ready() {
            ui(() -> {
                ready = true;
                for (String js : later) view.evaluateJavascript(js, null);
                later.clear();
                view.getRootView().invalidate();
            });
        }

        @JavascriptInterface
        public void pick(int slot) {
            ui(() -> host.picked(slot));
        }

        @JavascriptInterface
        public void edit(int slot) {
            ui(() -> host.edit(slot));
        }

        @JavascriptInterface
        public void add() {
            ui(host::add);
        }

        @JavascriptInterface
        public void reveal(boolean direct) {
            ui(() -> host.reveal(direct));
        }

        @JavascriptInterface
        public void done() {
            ui(host::done);
        }

        @JavascriptInterface
        public void haptic() {
            ui(host::haptic);
        }
    }
}
