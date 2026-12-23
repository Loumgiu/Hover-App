package fr.hover.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.biometrics.BiometricManager;
import android.hardware.biometrics.BiometricPrompt;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.CancellationSignal;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyPermanentlyInvalidatedException;
import android.security.keystore.KeyProperties;
import android.text.InputType;
import android.util.Base64;
import android.view.Display;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewTreeObserver;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import android.provider.MediaStore;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Hover : une fenêtre plein écran qui affiche la page servie par le PC. Toute l'interface vit sur le PC : une mise à jour du
 *  serveur est visible au prochain chargement, sans refaire cet APK. */
public class MainActivity extends Activity {
    private static final String PREFS = "hover", PCS = "pcs", NOW = "now", LOOK = "look";
    private static final int MAX_PCS = 12;
    private static final int UNLOCK = BiometricManager.Authenticators.BIOMETRIC_STRONG | BiometricManager.Authenticators.DEVICE_CREDENTIAL;
    private FrameLayout root;
    private WebView web;
    private NativeVideo video;             // vidéo affichée sous la page
    private Threshold front;               // « Mes PC » et ses animations, par-dessus la page
    private LinearLayout setup;
    private int editing = -1, probe = 0, trip = 0;   // PC dont on change l'adresse ; numéro du dernier relevé « en ligne », de la dernière ouverture
    private TextView message;
    private EditText field, codeField;
    private TextView setupTitle;
    private Button scan, byHand, go;
    private Button cancel;
    private boolean failed = false;
    private volatile String direct = "";   // adresse utilisée sans le relais (HTTPS)

    @Override
    protected void onCreate(Bundle state) {
        dress();
        super.onCreate(state);
        getWindow().setDecorFitsSystemWindows(false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor(paint()[0]));   // couleur du style pendant le démarrage ; noir ensuite, sous la vidéo

        web = new WebView(this);
        web.setBackgroundColor(Color.TRANSPARENT);   // la vidéo native est dessous ; le fond noir vient de « root »
        video = new NativeVideo(this, web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);   // le son du PC doit pouvoir démarrer
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        s.setSupportZoom(false);
        s.setBuiltInZoomControls(false);
        s.setUserAgentString(s.getUserAgentString() + " HoverApp/10");
        web.addJavascriptInterface(new Bridge(), "HoverApp");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                JSONObject pc = pc(now());
                if (req.isForMainFrame() && pc != null) {
                    failed = true;
                    trip++;
                    String text = Relay.at(now()).stranger() ? "La machine qui a répondu n'est pas « " + pc.optString("name") + " » : connexion bloquée. Si tu as réinstallé Hover sur ce PC, associe de nouveau le téléphone."
                            : "Impossible de joindre « " + pc.optString("name") + " ». Vérifie qu'il est allumé avec Hover lancé, et que Tailscale est activé sur ce téléphone si tu n'es pas sur le même Wi-Fi.";
                    if (front.covering()) {
                        front.fail(text);
                        check();
                    } else showPicker(text);
                }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (failed || url.startsWith("about:") || now() < 0) return;
                setup.setVisibility(View.GONE);
                int mine = trip;   // un PC pas encore à jour ne dit pas quand son accueil est prêt : simple fondu
                v.evaluateJavascript("typeof arriveGo", kind -> { if (kind == null || !kind.contains("function")) land(mine); });
                v.postDelayed(() -> land(mine), 9000);
            }
        });
        root.addView(video.view, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        front = new Threshold(this, new Front());
        root.addView(front.view, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        buildSetup();
        root.addView(setup, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setup.setVisibility(View.GONE);
        setContentView(root);

        // Le clavier réduit la zone affichée (la page suit sa forme) ; le reste de l'écran reste plein
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int ime = insets.getInsets(WindowInsets.Type.ime()).bottom;
            web.setPadding(0, 0, 0, ime);
            setup.setPadding(dp(24), dp(24) + insets.getInsets(WindowInsets.Type.systemBars()).top, dp(24), dp(24) + ime);
            return insets;
        });

        fastestScreen();
        hideBars();
        loadSaved();
        holdSplash();
        if (state == null && !offerPairing(getIntent())) openGift();
    }

    // ---- Style : celui choisi dans la page du PC, gardé ici pour « Mes PC » et pour l'ouverture ----
    private String look() {
        String s = prefs().getString(LOOK, "");
        return s.matches("levitation|machine|affiche|immersion|volets|horizon") ? s : "levitation";
    }

    /** Fond (haut, bas), texte, texte discret, bouton, texte du bouton. */
    private String[] paint() {
        switch (look()) {
            case "machine": return new String[]{"#e2e3de", "#c9cac4", "#1d1f1e", "#555854", "#f2541b", "#1d0a02"};
            case "affiche": return new String[]{"#ffffff", "#ffffff", "#101014", "#55555f", "#2438ff", "#ffffff"};
            case "immersion": return new String[]{"#17131f", "#4a2560", "#ffffff", "#d8d0e0", "#ffffff", "#17131f"};
            case "volets": return new String[]{"#ffffff", "#ffffff", "#111111", "#55555a", "#111111", "#ffffff"};
            case "horizon": return new String[]{"#0e1c46", "#345c9e", "#ffffff", "#e6eefb", "#ffffff", "#122042"};
            default: return new String[]{"#0b2c35", "#17505c", "#ffffff", "#c3d8da", "#ff6a4d", "#35100a"};
        }
    }

    /** Thème Android du style : fond de la fenêtre, et celui de l'icône affichée par Android à la prochaine ouverture. */
    private void dress() {
        String s = look();
        int theme = getResources().getIdentifier("Hover" + s.substring(0, 1).toUpperCase(java.util.Locale.ROOT) + s.substring(1), "style", getPackageName());
        if (theme == 0) return;
        setTheme(theme);
        if (Build.VERSION.SDK_INT >= 31) getSplashScreen().setSplashScreenTheme(theme);
    }

    /** L'icône d'Android reste jusqu'à ce que notre animation puisse commencer : pas d'écran vide entre les deux. */
    private void holdSplash() {
        if (!front.covering()) return;
        long start = System.currentTimeMillis();
        root.getViewTreeObserver().addOnPreDrawListener(new ViewTreeObserver.OnPreDrawListener() {
            @Override
            public boolean onPreDraw() {
                if (!front.ready() && System.currentTimeMillis() - start < 1500) {
                    root.postInvalidateDelayed(16);
                    return false;
                }
                root.getViewTreeObserver().removeOnPreDrawListener(this);
                return true;
            }
        });
    }

    /** Écran 90 ou 120 Hz : Android reste souvent à 60 si l'application ne demande rien. */
    private void fastestScreen() {
        Display d = getDisplay();
        if (d == null) return;
        Display.Mode now = d.getMode(), best = now;
        for (Display.Mode m : d.getSupportedModes())
            if (m.getPhysicalWidth() == now.getPhysicalWidth() && m.getPhysicalHeight() == now.getPhysicalHeight() && m.getRefreshRate() > best.getRefreshRate()) best = m;
        WindowManager.LayoutParams p = getWindow().getAttributes();
        p.preferredDisplayModeId = best.getModeId();
        getWindow().setAttributes(p);
    }

    /** Ouvre le PC par le relais local (voir Relay) ; directement si l'adresse est déjà en HTTPS. */
    private void open(int slot, String url) {
        Relay relay = Relay.at(slot);
        Uri u = Uri.parse(url);
        int port = u.getPort() > 0 ? u.getPort() : 80;
        direct = u.getEncodedAuthority();
        if ("http".equalsIgnoreCase(u.getScheme()) && u.getHost() != null && relay.target(null, u.getHost() + ":" + port)) {
            direct = "";
            url = u.buildUpon().encodedAuthority("127.0.0.1:" + relay.port).build().toString();
        }
        web.loadUrl(url);
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private void hideBars() {
        WindowInsetsController c = getWindow().getInsetsController();
        if (c != null) {
            c.hide(WindowInsets.Type.systemBars());
            c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) hideBars();
    }

    private void buildSetup() {
        setup = new LinearLayout(this);
        setup.setOrientation(LinearLayout.VERTICAL);
        setup.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = setupTitle = new TextView(this);
        title.setTextColor(Color.WHITE);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setTextSize(28);
        setup.addView(title);
        message = new TextView(this);
        message.setTextColor(Color.parseColor("#c3cad8"));
        message.setTextSize(15);
        message.setPadding(0, dp(8), 0, dp(16));
        setup.addView(message);
        scan = new Button(this);
        scan.setText("Scanner le QR code");
        scan.setOnClickListener(v -> openCamera());
        setup.addView(scan);
        byHand = new Button(this);
        byHand.setText("Saisir l'adresse et le code");
        byHand.setOnClickListener(v -> showFields(true));
        setup.addView(byHand);
        field = new EditText(this);
        field.setHint("Adresse du PC, par exemple 192.168.1.20:8000");
        field.setHintTextColor(Color.parseColor("#667085"));
        field.setTextColor(Color.WHITE);
        field.setSingleLine(true);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setImeOptions(EditorInfo.IME_ACTION_GO);
        field.setOnEditorActionListener((v, a, e) -> { connect(); return true; });
        setup.addView(field);
        codeField = new EditText(this);
        codeField.setHint("Code d'association (12 caractères)");
        codeField.setHintTextColor(Color.parseColor("#667085"));
        codeField.setTextColor(Color.WHITE);
        codeField.setSingleLine(true);
        codeField.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        codeField.setImeOptions(EditorInfo.IME_ACTION_GO);
        codeField.setOnEditorActionListener((v, a, e) -> { connect(); return true; });
        setup.addView(codeField);
        go = new Button(this);
        go.setText("Se connecter");
        go.setOnClickListener(v -> connect());
        setup.addView(go);
        cancel = new Button(this);
        cancel.setText("Annuler");
        cancel.setOnClickListener(v -> closeSetup());
        setup.addView(cancel);
    }

    // ---- Mes PC ----
    private SharedPreferences prefs() {
        return getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    /** Tous les PC : {slot, name, pc (nom Windows), hosts, id, alias, bio} ou, pour l'ancien accès par lien, {slot, name, url}. */
    private JSONArray pcs() {
        SharedPreferences p = prefs();
        try {
            if (p.contains(PCS)) return new JSONArray(p.getString(PCS, "[]"));
            JSONArray all = new JSONArray();   // versions 1 à 4 : un seul PC
            if (p.getString("id", null) != null) {
                all.put(new JSONObject().put("slot", 0).put("name", "Mon PC").put("pc", "").put("hosts", p.getString("hosts", "")).put("id", p.getString("id", ""))
                        .put("alias", p.getString("alias", "")).put("bio", p.getBoolean("bio", false)));
            } else if (p.getString("url", null) != null) {
                all.put(new JSONObject().put("slot", 0).put("name", "Mon PC").put("url", p.getString("url", "")));
            }
            p.edit().putString(PCS, all.toString()).putInt(NOW, all.length() > 0 ? 0 : -1).remove("id").remove("hosts").remove("alias").remove("bio").remove("url").commit();
            return all;
        } catch (JSONException e) {
            return new JSONArray();
        }
    }

    private JSONObject pc(int slot) {
        JSONArray all = pcs();
        for (int i = 0; i < all.length(); i++)
            if (all.optJSONObject(i).optInt("slot", -1) == slot) return all.optJSONObject(i);
        return null;
    }

    /** Ajoute ou remplace le PC de cette place ; null pour l'enlever. */
    private void store(int slot, JSONObject pc) {
        JSONArray all = pcs(), next = new JSONArray();
        boolean done = false;
        for (int i = 0; i < all.length(); i++) {
            JSONObject o = all.optJSONObject(i);
            if (o.optInt("slot", -1) != slot) next.put(o);
            else if (pc != null) {
                next.put(pc);
                done = true;
            }
        }
        if (pc != null && !done) next.put(pc);
        prefs().edit().putString(PCS, next.toString()).commit();
    }

    private int freeSlot() {
        for (int i = 0; i < MAX_PCS; i++) if (pc(i) == null) return i;
        return -1;
    }

    /** PC ouvert, ou -1 après une déconnexion. */
    private int now() {
        pcs();   // reprise des anciennes versions, si besoin
        return prefs().getInt(NOW, -1);
    }

    /** Ouvre ce PC avec l'animation de lancement (démarrage, association, nouvelle adresse). */
    private void openPc(int slot) {
        if (pc(slot) != null) front.launch(look(), pcs(), slot);
        load(slot);
    }

    private void load(int slot) {
        JSONObject pc = pc(slot);
        if (pc == null) {
            showPicker(null);
            return;
        }
        prefs().edit().putInt(NOW, slot).commit();
        failed = false;
        trip++;
        setup.setVisibility(View.GONE);
        if (pc.has("url")) {
            open(slot, pc.optString("url"));
            return;
        }
        if (pc.has("id") && pc.optString("tls").isEmpty() && vpn()) learn(slot, pc);
        else reach(slot, pc);
    }

    private void reach(int slot, JSONObject pc) {
        String[] hosts = pc.optString("hosts").split(",");
        String pin = pc.optString("tls");
        Relay relay = Relay.at(slot);
        boolean ok = relay.target(pin, hosts);
        if (!ok && !pin.isEmpty()) {   // jamais de liaison en clair vers un PC qu'on sait vérifier
            showPicker("Le relais du téléphone n'a pas démarré. Ferme Hover puis rouvre-le.");
            return;
        }
        direct = ok ? "" : hosts[0];
        web.loadUrl("http://" + (ok ? "127.0.0.1:" + relay.port : hosts[0]) + "/");
    }

    private boolean vpn() {
        ConnectivityManager m = getSystemService(ConnectivityManager.class);
        NetworkCapabilities c = m == null ? null : m.getNetworkCapabilities(m.getActiveNetwork());
        return c != null && c.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
    }

    /** Téléphone associé avant la liaison chiffrée : l'empreinte du PC est demandée une fois, par Tailscale seulement. */
    private void learn(int slot, JSONObject pc) {
        int mine = trip;
        new Thread(() -> {
            String pin = null;
            for (String h : pc.optString("hosts").split(",")) {
                if (pin == null && h.matches("100\\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\\.[0-9]{1,3}\\.[0-9]{1,3}:[0-9]{1,5}")) pin = Pairing.fingerprint(h);
            }
            String found = pin;
            runOnUiThread(() -> {
                if (isDestroyed() || mine != trip || now() != slot) return;
                if (found != null) {
                    try {
                        store(slot, pc.put("tls", found));
                    } catch (JSONException e) {
                        return;
                    }
                }
                reach(slot, pc);
            });
        }).start();
    }

    /** Secours : la page du PC est là mais n'a pas prévenu ; on la montre quand même. */
    private void land(int mine) {
        if (mine == trip && !failed && now() >= 0 && front.covering()) front.arrive(new JSONArray(), true);
    }

    /** Écran « Mes PC » : un appui ouvre le PC. */
    private void showPicker(String text) {
        JSONArray all = pcs();
        if (all.length() == 0) {
            front.hide();
            showSetup(text, -1);
            return;
        }
        setup.setVisibility(View.GONE);
        front.list(look(), all, text);
        check();
    }

    /** Relève quels PC répondent. */
    private void check() {
        JSONArray all = pcs();
        int round = ++probe;
        for (int i = 0; i < all.length(); i++) {
            JSONObject pc = all.optJSONObject(i);
            int slot = pc.optInt("slot");
            String[] hosts = pc.has("url") ? Pairing.cleanHosts(Uri.parse(pc.optString("url")).getEncodedAuthority()) : pc.optString("hosts").split(",");
            new Thread(() -> {
                boolean up = hosts != null && Relay.reachable(hosts);
                runOnUiThread(() -> { if (round == probe && !isDestroyed()) front.up(slot, up); });
            }).start();
        }
    }

    private class Front implements Threshold.Host {
        @Override
        public void picked(int slot) {
            load(slot);
        }

        @Override
        public void edit(int slot) {
            manage(slot);
        }

        @Override
        public void add() {
            showSetup(null, -1);
        }

        @Override
        public void reveal(boolean direct) {
            root.setBackgroundColor(Color.BLACK);
            web.evaluateJavascript("typeof arriveGo === 'function' && arriveGo(" + direct + ")", null);
        }

        @Override
        public void done() {
            root.setBackgroundColor(Color.BLACK);
            front.hide();
            web.requestFocus();
        }

        @Override
        public void haptic() {
            if (prefs().getBoolean("touch", true)) buzz("tick", false);
        }
    }

    private void manage(int slot) {
        JSONObject pc = pc(slot);
        if (pc == null) return;
        new AlertDialog.Builder(this).setTitle(pc.optString("name")).setItems(new String[]{"Renommer", "Changer l'adresse", "Oublier ce PC"}, (d, which) -> {
            if (which == 0) rename(slot, pc);
            else if (which == 1) showSetup(null, slot);
            else forget(slot, pc);
        }).show();
    }

    private void rename(int slot, JSONObject pc) {
        EditText name = new EditText(this);
        name.setSingleLine(true);
        name.setText(pc.optString("name"));
        name.setSelection(name.length());
        new AlertDialog.Builder(this).setTitle("Nom de ce PC").setView(name).setNegativeButton("Annuler", null).setPositiveButton("Enregistrer", (d, w) -> {
            String s = name.getText().toString().trim();
            if (s.isEmpty()) return;
            try {
                store(slot, pc.put("name", s.substring(0, Math.min(30, s.length()))));
            } catch (JSONException e) {
                return;
            }
            showPicker(null);
        }).show();
    }

    private void forget(int slot, JSONObject pc) {
        new AlertDialog.Builder(this).setTitle("Oublier « " + pc.optString("name") + " » ?")
                .setMessage("Sa clé sera effacée de ce téléphone. Pour t'y reconnecter, il faudra scanner un nouveau QR code. Tu peux aussi retirer ce téléphone dans la fenêtre Hover du PC.")
                .setNegativeButton("Annuler", null).setPositiveButton("Oublier", (d, w) -> {
                    if (pc.has("alias")) deleteKey(pc.optString("alias"));
                    store(slot, null);
                    if (now() == slot) leave();
                    showPicker(null);
                }).show();
    }

    private void leave() {
        prefs().edit().putInt(NOW, -1).commit();
        trip++;
        video.hide();
        web.stopLoading();
        web.postDelayed(() -> { if (now() < 0) web.loadUrl("about:blank"); }, 400);   // une fois « Mes PC » par-dessus
    }

    private void showSetup(String text, int slot) {
        editing = slot;
        JSONObject pc = pc(slot);
        message.setText(text != null ? text : pc != null ? "Adresse de « " + pc.optString("name") + " »" : "Sur le PC, ouvre Hover et clique sur « Associer un téléphone ». Scanne le QR code, puis appuie sur « Associer à ce PC » dans la page qui s'ouvre.");
        setupTitle.setText(pc != null ? "Changer l'adresse" : pcs().length() > 0 ? "Ajouter un PC" : "Bienvenue dans Hover");
        showFields(pc != null);
        field.setText(pc == null ? "" : pc.has("url") ? pc.optString("url") : pc.optString("hosts"));
        codeField.setText("");
        cancel.setVisibility(pcs().length() > 0 ? View.VISIBLE : View.GONE);
        String[] c = paint();
        setup.setBackground(new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{Color.parseColor(c[0]), Color.parseColor(c[1])}));
        setupTitle.setTextColor(Color.parseColor(c[2]));
        message.setTextColor(Color.parseColor(c[3]));
        for (EditText e : new EditText[]{field, codeField}) {
            e.setTextColor(Color.parseColor(c[2]));
            e.setHintTextColor(Color.parseColor(c[3]));
        }
        for (Button b : new Button[]{scan, byHand, go, cancel}) {
            b.setAllCaps(false);
            b.setTextSize(17);
            b.setTextColor(Color.parseColor(b == scan || b == go ? c[5] : c[2]));
            GradientDrawable g = new GradientDrawable();
            g.setCornerRadius(dp(16));
            if (b == scan || b == go) g.setColor(Color.parseColor(c[4]));
            else g.setStroke(dp(1), Color.parseColor(c[3]));
            b.setBackground(g);
            LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(56));
            p.topMargin = dp(12);
            b.setLayoutParams(p);
        }
        setup.setVisibility(View.VISIBLE);
    }

    /** Saisie à la main : cachée tant qu'on n'en a pas besoin. */
    private void showFields(boolean on) {
        int shown = on ? View.VISIBLE : View.GONE, hidden = on ? View.GONE : View.VISIBLE;
        field.setVisibility(shown);
        codeField.setVisibility(shown);
        go.setVisibility(shown);
        scan.setVisibility(hidden);
        byHand.setVisibility(hidden);
    }

    /** L'appareil photo du téléphone lit les QR codes : pas besoin de demander l'accès à la caméra. */
    private void openCamera() {
        try {
            startActivity(new Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA));
        } catch (RuntimeException e) {
            tell("Ouvre l'appareil photo et vise le QR code affiché sur le PC.");
        }
    }

    private void connect() {
        String url = field.getText().toString().trim();
        if (url.isEmpty()) return;
        JSONObject pc = pc(editing);
        String typed = codeField.getText().toString().trim();
        boolean link = url.contains("token=") || url.startsWith("https://");   // ancien accès par lien
        if (!typed.isEmpty() || !link) {
            String[] hosts = Pairing.cleanHosts(url);
            String code = Pairing.cleanCode(typed);
            if (hosts == null) {
                message.setText("Adresse illisible. Exemple : 192.168.1.20:8000");
            } else if (!typed.isEmpty()) {
                if (code == null) message.setText("Le code contient 12 caractères, comme AB12-CD34-EF56.");
                else pair(hosts, code, null);
            } else if (pc != null && pc.has("id")) {   // déjà associé : seule l'adresse change
                try {
                    store(editing, pc.put("hosts", String.join(",", hosts)));
                } catch (JSONException e) {
                    return;
                }
                openPc(editing);
            } else {
                message.setText("Saisis aussi le code affiché par Hover sur le PC.");
            }
            return;
        }
        if (!url.contains("://")) url = "http://" + url;
        int slot = pc != null ? editing : freeSlot();
        if (slot < 0) {
            message.setText("Trop de PC : oublies-en un d'abord.");
            return;
        }
        try {
            store(slot, new JSONObject().put("slot", slot).put("name", pc != null ? pc.optString("name") : "PC " + (slot + 1)).put("url", url));
        } catch (JSONException e) {
            return;
        }
        openPc(slot);
    }

    // ---- Association (QR code du PC) ----
    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        offerPairing(intent);
    }

    /** Lien hover://pair du QR code. N'importe quel site peut ouvrir ce lien : rien ne se fait sans l'accord de l'utilisateur. */
    private boolean offerPairing(Intent intent) {
        Uri u = intent == null ? null : intent.getData();
        if (u == null || !"hover".equals(u.getScheme())) return false;
        setIntent(new Intent());
        offer(u);
        return true;
    }

    /** Première ouverture après un téléchargement depuis la page du QR code : l'adresse et le code sont déjà là (voir Gift). */
    private void openGift() {
        String gift = Gift.read(getPackageCodePath());
        if (gift == null || gift.equals(prefs().getString("gift", null))) return;
        prefs().edit().putString("gift", gift).apply();   // proposé une seule fois
        Uri u = Uri.parse("hover://pair?" + gift);
        long until = 0;
        try {
            until = Long.parseLong(String.valueOf(u.getQueryParameter("t")));
        } catch (NumberFormatException e) {
            // sans date : considéré comme expiré
        }
        if (System.currentTimeMillis() < until) offer(u);
        else if (pcs().length() == 0) showSetup("Le QR code a expiré. Affiche-en un nouveau sur le PC, puis scanne-le.", -1);
    }

    private void offer(Uri u) {
        String code = Pairing.cleanCode(u.getQueryParameter("c"));
        String[] hosts = Pairing.cleanHosts(u.getQueryParameter("h"));
        if (code == null || hosts == null) {
            tell("Ce QR code est incomplet. Affiche-en un nouveau sur le PC.");
            return;
        }
        String name = String.valueOf(u.getQueryParameter("n"));
        String f = u.getQueryParameter("f"), pin = f != null && f.matches("[0-9a-f]{64}") ? f : null;
        new AlertDialog.Builder(this).setTitle("Associer ce téléphone ?")
                .setMessage("PC : " + name.substring(0, Math.min(40, name.length())) + "\nAdresse : " + String.join(", ", hosts)
                        + "\n\nAccepte seulement si tu viens de scanner le QR code sur ton propre PC.")
                .setPositiveButton("Associer", (d, w) -> pair(hosts, code, pin)).setNegativeButton("Annuler", null).show();
    }

    /** Effets réglés par le fabricant du téléphone : plus nets qu'une simple durée. */
    private void buzz(String kind, boolean strong) {
        Vibrator v = getSystemService(Vibrator.class);
        if (v == null || !v.hasVibrator()) return;
        int e = "heavy".equals(kind) ? (strong ? VibrationEffect.EFFECT_DOUBLE_CLICK : VibrationEffect.EFFECT_HEAVY_CLICK)
                : "click".equals(kind) ? (strong ? VibrationEffect.EFFECT_HEAVY_CLICK : VibrationEffect.EFFECT_CLICK)
                : strong ? VibrationEffect.EFFECT_CLICK : VibrationEffect.EFFECT_TICK;
        v.vibrate(VibrationEffect.createPredefined(e));
    }

    private void tell(String text) {
        new AlertDialog.Builder(this).setMessage(text).setPositiveButton("OK", null).show();
    }

    private void pair(String[] hosts, String code, String shown) {
        AlertDialog wait = new AlertDialog.Builder(this).setMessage("Association en cours…").setCancelable(false).show();
        new Thread(() -> {
            String alias = "hover-" + System.currentTimeMillis(), error;
            int slot = -1;
            try {
                boolean bio = getSystemService(KeyguardManager.class).isDeviceSecure();   // sans verrouillage d'écran : le PIN de Hover reste demandé
                String pub = Base64.encodeToString(createKey(alias, bio).getPublic().getEncoded(), Base64.NO_WRAP);
                String name = Build.MANUFACTURER + " " + Build.MODEL;
                String[] r = Pairing.post(hosts, new JSONObject().put("name", name).put("pub", pub).put("bio", bio)
                        .put("mac", Pairing.mac(code, "pair", pub, bio ? "1" : "0", name)).toString());
                JSONObject body = new JSONObject(r[1]);
                if (!"200".equals(r[0])) throw new IOException(body.optString("detail", "erreur " + r[0]));
                String id = body.getString("id");
                if (!Pairing.same(Pairing.mac(code, "paired", id), body.getString("mac"))) throw new IOException("ce PC n'a pas affiché ce code");
                // empreinte du certificat : celle du QR code lu sur l'écran du PC, sinon celle de la réponse, signée avec le code
                String pin = body.optString("tls");
                if (!pin.isEmpty() && !Pairing.same(Pairing.mac(code, "tls", pin), body.optString("tls_mac"))) throw new IOException("réponse modifiée en route");
                if (shown != null) {
                    if (!pin.isEmpty() && !pin.equals(shown)) throw new IOException("ce n'est pas le PC du QR code");
                    pin = shown;
                }
                String windows = body.optString("pc", "PC");
                int place = samePc(windows, hosts);
                JSONObject old = pc(place);
                if (old == null) place = freeSlot();
                if (place < 0) throw new IOException("trop de PC, oublies-en un d'abord");
                boolean named = old != null && !old.optString("name").equals("Mon PC");
                store(place, new JSONObject().put("slot", place).put("name", named ? old.optString("name") : windows).put("pc", windows)
                        .put("hosts", String.join(",", hosts)).put("id", id).put("alias", alias).put("bio", bio).put("tls", pin));
                if (old != null && old.has("alias")) deleteKey(old.optString("alias"));
                slot = place;
                error = null;
            } catch (Exception e) {
                deleteKey(alias);
                error = e.getMessage() == null ? e.toString() : e.getMessage();
            }
            String result = error;
            int opened = slot;
            runOnUiThread(() -> {
                if (isDestroyed()) return;
                wait.dismiss();
                if (result == null) openPc(opened);
                else tell("Association impossible : " + result);
            });
        }).start();
    }

    /** Place du même PC déjà enregistré (associé de nouveau, ou passage de l'ancien lien au QR code), sinon -1. */
    private int samePc(String windows, String[] hosts) {
        JSONArray all = pcs();
        for (int i = 0; i < all.length(); i++) {
            JSONObject o = all.optJSONObject(i);
            String known = o.optString("pc");
            if (known.equals(windows)) return o.optInt("slot");
            if (known.isEmpty())   // nom Windows inconnu : on compare les adresses
                for (String h : hosts) if ((o.optString("hosts") + o.optString("url")).contains(h)) return o.optInt("slot");
        }
        return -1;
    }

    /** Clé créée dans la puce de sécurité : elle ne peut pas en sortir, et ne signe qu'après l'empreinte ou le code du téléphone. */
    private static KeyPair createKey(String alias, boolean bio) throws Exception {
        KeyGenParameterSpec.Builder b = new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN)
                .setAlgorithmParameterSpec(new ECGenParameterSpec("secp256r1")).setDigests(KeyProperties.DIGEST_SHA256);
        if (bio) b.setUserAuthenticationRequired(true).setUserAuthenticationParameters(0, KeyProperties.AUTH_BIOMETRIC_STRONG | KeyProperties.AUTH_DEVICE_CREDENTIAL);
        KeyPairGenerator g = KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore");
        g.initialize(b.build());
        return g.generateKeyPair();
    }

    private static void deleteKey(String alias) {
        try {
            KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            ks.deleteEntry(alias);
        } catch (Exception e) {
            // clé absente : rien à effacer
        }
    }

    private void signed(int slot, String sig, String error) {
        runOnUiThread(() -> {
            if (slot != now()) return;   // on a changé de PC entre-temps
            web.evaluateJavascript("window.onSigned && onSigned(" + (sig == null ? "null" : JSONObject.quote(sig)) + "," + (error == null ? "null" : JSONObject.quote(error)) + ")", null);
        });
    }

    /** Signe le défi du PC. Le texte signé est construit ici : la page ne peut rien faire signer d'autre. */
    private void sign(String nonce) {
        int slot = now();
        JSONObject pc = pc(slot);
        if (pc == null) return;
        try {
            if (nonce == null || !nonce.matches("[A-Za-z0-9_-]{20,100}")) throw new IOException("Défi illisible");
            byte[] text = ("hover-login|" + pc.optString("id") + "|" + nonce).getBytes(StandardCharsets.UTF_8);
            KeyStore ks = KeyStore.getInstance("AndroidKeyStore");
            ks.load(null);
            PrivateKey key = (PrivateKey) ks.getKey(pc.optString("alias"), null);
            if (key == null) throw new IOException("Clé introuvable : associe de nouveau ce téléphone.");
            Signature s = Signature.getInstance("SHA256withECDSA");
            s.initSign(key);
            if (!pc.optBoolean("bio")) {
                s.update(text);
                signed(slot, Base64.encodeToString(s.sign(), Base64.NO_WRAP), null);
                return;
            }
            new BiometricPrompt.Builder(this).setTitle("Hover").setSubtitle("Se connecter à " + pc.optString("name")).setAllowedAuthenticators(UNLOCK).build()
                    .authenticate(new BiometricPrompt.CryptoObject(s), new CancellationSignal(), getMainExecutor(), new BiometricPrompt.AuthenticationCallback() {
                        @Override
                        public void onAuthenticationSucceeded(BiometricPrompt.AuthenticationResult r) {
                            try {
                                Signature ok = r.getCryptoObject().getSignature();
                                ok.update(text);
                                signed(slot, Base64.encodeToString(ok.sign(), Base64.NO_WRAP), null);
                            } catch (Exception e) {
                                signed(slot, null, "Signature impossible : " + e.getMessage());
                            }
                        }

                        @Override
                        public void onAuthenticationError(int code, CharSequence text) {
                            signed(slot, null, String.valueOf(text));
                        }
                    });
        } catch (KeyPermanentlyInvalidatedException e) {
            signed(slot, null, "Le verrouillage du téléphone a changé : associe-le de nouveau.");
        } catch (Exception e) {
            signed(slot, null, e.getMessage() == null ? e.toString() : e.getMessage());
        }
    }

    private void loadSaved() {
        if (now() >= 0) openPc(now());
        else if (pcs().length() == 0) showSetup(null, -1);
        else {
            front.launch(look(), pcs(), -1);
            check();
        }
    }

    private void closeSetup() {
        setup.setVisibility(View.GONE);
        if (now() < 0 || failed) showPicker(null);
    }

    @Override
    public void onBackPressed() {
        if (setup.getVisibility() == View.VISIBLE && pcs().length() > 0) {
            closeSetup();
            return;
        }
        if (front.covering() && now() >= 0 && !failed) {   // connexion en cours : on revient à la liste
            leave();
            front.fail(null);
            check();
            return;
        }
        if (front.covering() || setup.getVisibility() == View.VISIBLE) {
            moveTaskToBack(true);
            return;
        }
        // Retour = refermer la fenêtre du PC affichée (retour à l'accueil Hover) ; sinon on met l'application en arrière-plan
        web.evaluateJavascript("(function(){try{if(typeof closeView==='function'&&typeof current!=='undefined'&&current){closeView();return 'closed';}}catch(e){}return 'none';})()",
                value -> { if (value == null || !value.contains("closed")) moveTaskToBack(true); });
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        if (front.covering()) front.view.onResume();
    }

    @Override
    protected void onPause() {
        web.onPause();
        front.view.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        video.destroy();
        super.onDestroy();
    }

    /** Appelé par la page (Paramètres > Changer l'adresse du PC). */
    private class Bridge {
        @JavascriptInterface
        public void changeAddress() {
            runOnUiThread(() -> showSetup(null, now()));
        }

        /** Bouton « Déconnexion » de la page : retour à « Mes PC ». */
        @JavascriptInterface
        public void disconnect() {
            runOnUiThread(() -> {
                leave();
                showPicker(null);
            });
        }

        @JavascriptInterface
        public String pcName() {
            JSONObject pc = pc(now());
            return pc == null ? "" : pc.optString("name");
        }

        /** Style de l'interface, commun à tous les PC ; vide tant qu'aucun n'a été choisi. */
        @JavascriptInterface
        public String look() {
            return prefs().getString(LOOK, "");
        }

        @JavascriptInterface
        public void setLook(String look, boolean touch) {
            if (look == null || !look.matches("[a-z]{1,20}")) return;
            prefs().edit().putString(LOOK, look).putBoolean("touch", touch).apply();
            runOnUiThread(() -> { if (Build.VERSION.SDK_INT >= 31 && !isDestroyed()) dress(); });
        }

        /** L'accueil (ou l'écran de verrouillage) est prêt. Vrai si « Mes PC » le cache encore et va s'effacer. */
        @JavascriptInterface
        public boolean arrived(String rects, boolean plain) {
            if (!front.covering()) return false;
            JSONArray r;
            try {
                r = new JSONArray(rects);
            } catch (JSONException e) {
                r = new JSONArray();
            }
            JSONArray all = r;
            runOnUiThread(() -> { if (!isDestroyed()) front.arrive(all, plain); });
            return true;
        }

        @JavascriptInterface
        public void haptic(String kind, boolean strong) {
            buzz(kind, strong);
        }

        @JavascriptInterface
        public String host() {
            return direct.isEmpty() ? Relay.at(Math.max(0, now())).host() : direct;
        }

        /** Identifiant donné par le PC à l'association ; vide si ce téléphone utilise encore l'ancien lien. */
        @JavascriptInterface
        public String pairedId() {
            JSONObject pc = pc(now());
            return pc == null ? "" : pc.optString("id");
        }

        @JavascriptInterface
        public void sign(String nonce) {
            runOnUiThread(() -> MainActivity.this.sign(nonce));
        }

        @JavascriptInterface
        public String version() {
            return "10";
        }

        // Lecteur vidéo natif (voir NativeVideo)
        @JavascriptInterface
        public int videoOpen(String mime, int w, int h) {
            return video.open(String.valueOf(mime), w, h);
        }

        @JavascriptInterface
        public int videoFeed(int id, int n, String data, double due) {
            return video.feed(id, n, data, due);
        }

        @JavascriptInterface
        public int videoPending(int id) {
            return video.pending(id);
        }

        @JavascriptInterface
        public String videoShown(int id) {
            return video.shown(id);
        }

        @JavascriptInterface
        public void videoWatch(int id) {
            video.watch(id);
        }

        @JavascriptInterface
        public String videoName(int id) {
            return video.name(id);
        }

        @JavascriptInterface
        public void videoClose(int id) {
            video.close(id);
        }

        @JavascriptInterface
        public void videoPlace(double x, double y, double w, double h) {
            video.place(x, y, w, h);
        }

        @JavascriptInterface
        public void videoHide() {
            video.hide();
        }

        @JavascriptInterface
        public double videoNow() {
            return System.nanoTime() / 1e6;
        }
    }
}
