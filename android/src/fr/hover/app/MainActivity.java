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
import android.widget.ScrollView;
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
    private static final String PREFS = "hover", PCS = "pcs", NOW = "now";
    private static final int MAX_PCS = 12;
    private static final int UNLOCK = BiometricManager.Authenticators.BIOMETRIC_STRONG | BiometricManager.Authenticators.DEVICE_CREDENTIAL;
    private FrameLayout root;
    private WebView web;
    private NativeVideo video;             // vidéo affichée sous la page
    private LinearLayout setup, cards;
    private ScrollView picker;
    private TextView note;
    private int editing = -1, probe = 0;   // PC dont on change l'adresse ; numéro du dernier relevé « en ligne »
    private TextView message;
    private EditText field, codeField;
    private TextView setupTitle;
    private Button scan, byHand, go;
    private Button cancel;
    private boolean loadedOnce = false, failed = false;
    private volatile String direct = "";   // adresse utilisée sans le relais (HTTPS)

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setDecorFitsSystemWindows(false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.BLACK);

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
        s.setUserAgentString(s.getUserAgentString() + " HoverApp/7");
        web.addJavascriptInterface(new Bridge(), "HoverApp");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                JSONObject pc = pc(now());
                if (req.isForMainFrame() && pc != null) {
                    failed = true;
                    showPicker("Impossible de joindre « " + pc.optString("name") + " ». Vérifie qu'il est allumé avec Hover lancé, et que Tailscale est activé sur ce téléphone si tu n'es pas sur le même Wi-Fi.");
                }
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (!failed && !url.startsWith("about:") && now() >= 0) {
                    loadedOnce = true;
                    setup.setVisibility(View.GONE);
                    picker.setVisibility(View.GONE);
                }
            }
        });
        root.addView(video.view, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        buildPicker();
        root.addView(picker, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        buildSetup();
        root.addView(setup, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setup.setVisibility(View.GONE);
        setContentView(root);

        // Le clavier réduit la zone affichée (la page suit sa forme) ; le reste de l'écran reste plein
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int ime = insets.getInsets(WindowInsets.Type.ime()).bottom;
            web.setPadding(0, 0, 0, ime);
            cards.setPadding(dp(24), dp(28) + insets.getInsets(WindowInsets.Type.systemBars()).top, dp(24), dp(28));
            setup.setPadding(dp(24), dp(24) + insets.getInsets(WindowInsets.Type.systemBars()).top, dp(24), dp(24) + ime);
            return insets;
        });

        fastestScreen();
        hideBars();
        loadSaved();
        if (state == null && !offerPairing(getIntent())) openGift();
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
        if ("http".equalsIgnoreCase(u.getScheme()) && u.getHost() != null && relay.target(u.getHost() + ":" + port)) {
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
        setup.setBackground(sky());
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

    private void openPc(int slot) {
        JSONObject pc = pc(slot);
        if (pc == null) {
            showPicker(null);
            return;
        }
        prefs().edit().putInt(NOW, slot).commit();
        failed = false;
        setup.setVisibility(View.GONE);
        note.setText("Connexion à « " + pc.optString("name") + " »…");
        if (pc.has("url")) {
            open(slot, pc.optString("url"));
            return;
        }
        String[] hosts = pc.optString("hosts").split(",");
        Relay relay = Relay.at(slot);
        boolean ok = relay.target(hosts);
        direct = ok ? "" : hosts[0];
        web.loadUrl("http://" + (ok ? "127.0.0.1:" + relay.port : hosts[0]) + "/");
    }

    private GradientDrawable sky() {
        return new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, new int[]{Color.parseColor("#0b2c35"), Color.parseColor("#17505c")});
    }

    private GradientDrawable round(String color) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(Color.parseColor(color));
        g.setCornerRadius(dp(18));
        return g;
    }

    private TextView text(String s, int size, String color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(size);
        t.setTextColor(Color.parseColor(color));
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private void buildPicker() {
        cards = new LinearLayout(this);
        cards.setOrientation(LinearLayout.VERTICAL);
        cards.setPadding(dp(24), dp(28), dp(24), dp(28));
        picker = new ScrollView(this);
        picker.setFillViewport(true);
        picker.setBackground(sky());
        picker.setClickable(true);
        picker.addView(cards);
        picker.setVisibility(View.GONE);
        note = text("", 15, "#a9c9cd", false);
        note.setPadding(0, dp(8), 0, dp(20));
    }

    /** Écran « Mes PC » : un appui ouvre le PC. */
    private void showPicker(String text) {
        JSONArray all = pcs();
        if (all.length() == 0) {
            showSetup(text, -1);
            return;
        }
        int round = ++probe;
        setup.setVisibility(View.GONE);
        cards.removeAllViews();
        cards.addView(text("Mes PC", 32, "#ffffff", true));
        note.setText(text != null ? text : "Choisis l'ordinateur à contrôler.");
        cards.addView(note);
        for (int i = 0; i < all.length(); i++) {
            JSONObject pc = all.optJSONObject(i);
            int slot = pc.optInt("slot");
            LinearLayout card = new LinearLayout(this), names = new LinearLayout(this);
            card.setGravity(Gravity.CENTER_VERTICAL);
            card.setBackground(round("#eef6f5"));
            card.setPadding(dp(20), dp(16), dp(8), dp(16));
            card.setMinimumHeight(dp(84));
            names.setOrientation(LinearLayout.VERTICAL);
            names.addView(text(pc.optString("name"), 20, "#0b2c35", true));
            TextView state = text("Recherche…", 14, "#42656d", false);
            names.addView(state);
            card.addView(names, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
            TextView more = text("Modifier", 15, "#a5341c", true);
            more.setPadding(dp(14), dp(14), dp(14), dp(14));
            more.setContentDescription("Modifier " + pc.optString("name"));
            more.setOnClickListener(v -> manage(slot));
            card.addView(more);
            card.setOnClickListener(v -> openPc(slot));
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.bottomMargin = dp(14);
            cards.addView(card, lp);
            String[] hosts = pc.has("url") ? Pairing.cleanHosts(Uri.parse(pc.optString("url")).getEncodedAuthority()) : pc.optString("hosts").split(",");
            new Thread(() -> {
                boolean up = hosts != null && Relay.reachable(hosts);
                runOnUiThread(() -> {
                    if (round != probe) return;
                    state.setText(up ? "● En ligne" : "Éteint ou injoignable");
                    if (up) state.setTextColor(Color.parseColor("#0d6b49"));
                });
            }).start();
        }
        TextView add = text("Ajouter un PC", 18, "#35100a", true);
        add.setGravity(Gravity.CENTER);
        add.setBackground(round("#ff6a4d"));
        add.setPadding(dp(16), dp(17), dp(16), dp(17));
        add.setOnClickListener(v -> showSetup(null, -1));
        cards.addView(add, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        picker.setVisibility(View.VISIBLE);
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
        loadedOnce = false;
        video.hide();
        web.loadUrl("about:blank");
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
                else pair(hosts, code);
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
        new AlertDialog.Builder(this).setTitle("Associer ce téléphone ?")
                .setMessage("PC : " + name.substring(0, Math.min(40, name.length())) + "\nAdresse : " + String.join(", ", hosts)
                        + "\n\nAccepte seulement si tu viens de scanner le QR code sur ton propre PC.")
                .setPositiveButton("Associer", (d, w) -> pair(hosts, code)).setNegativeButton("Annuler", null).show();
    }

    private void tell(String text) {
        new AlertDialog.Builder(this).setMessage(text).setPositiveButton("OK", null).show();
    }

    private void pair(String[] hosts, String code) {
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
                String windows = body.optString("pc", "PC");
                int place = samePc(windows, hosts);
                JSONObject old = pc(place);
                if (old == null) place = freeSlot();
                if (place < 0) throw new IOException("trop de PC, oublies-en un d'abord");
                boolean named = old != null && !old.optString("name").equals("Mon PC");
                store(place, new JSONObject().put("slot", place).put("name", named ? old.optString("name") : windows).put("pc", windows)
                        .put("hosts", String.join(",", hosts)).put("id", id).put("alias", alias).put("bio", bio));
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
        else showPicker(null);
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
        if (picker.getVisibility() == View.VISIBLE || setup.getVisibility() == View.VISIBLE) {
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
    }

    @Override
    protected void onPause() {
        web.onPause();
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

        /** Effets réglés par le fabricant du téléphone : plus nets qu'une simple durée. */
        @JavascriptInterface
        public void haptic(String kind, boolean strong) {
            Vibrator v = getSystemService(Vibrator.class);
            if (v == null || !v.hasVibrator()) return;
            int e = "heavy".equals(kind) ? (strong ? VibrationEffect.EFFECT_DOUBLE_CLICK : VibrationEffect.EFFECT_HEAVY_CLICK)
                    : "click".equals(kind) ? (strong ? VibrationEffect.EFFECT_HEAVY_CLICK : VibrationEffect.EFFECT_CLICK)
                    : strong ? VibrationEffect.EFFECT_CLICK : VibrationEffect.EFFECT_TICK;
            v.vibrate(VibrationEffect.createPredefined(e));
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
            return "7";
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
