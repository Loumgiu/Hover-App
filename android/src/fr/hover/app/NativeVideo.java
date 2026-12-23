package fr.hover.app;

import android.app.Activity;
import android.content.Context;
import android.media.MediaCodec;
import android.media.MediaCodecInfo;
import android.media.MediaCodecList;
import android.media.MediaFormat;
import android.net.wifi.WifiManager;
import android.util.Base64;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.view.View;
import android.webkit.WebView;
import java.nio.ByteBuffer;
import java.util.ArrayDeque;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicInteger;

/** Vidéo décodée par la puce du téléphone et affichée sous la page (rendue transparente à cet endroit) : elle ne passe plus par le dessin de la page.
 *  La page garde tout le reste : réseau, ordre des images, accusés, réglages. Au moindre souci on la prévient, et elle reprend son propre lecteur. */
final class NativeVideo implements SurfaceHolder.Callback {
    private static final int MAX_HELD = 5;        // images décodées en attente de leur heure : au-delà, la puce manquerait de place
    private final Activity activity;
    private final WebView web;
    final SurfaceView view;
    private volatile boolean ready = false;       // surface disponible
    private Session now;                          // protégée par « this »
    private int serial = 0;
    private WifiManager.WifiLock wifi;

    NativeVideo(Activity activity, WebView web) {
        this.activity = activity;
        this.web = web;
        view = new SurfaceView(activity);
        view.setPivotX(0);
        view.setPivotY(0);
        view.setVisibility(View.GONE);
        view.getHolder().addCallback(this);
    }

    // ---- appelé par la page (hors du fil d'affichage) ----
    /** Nouveau décodeur ; 0 si ce format n'a pas de puce dédiée. */
    synchronized int open(String mime, int w, int h) {
        if (!mime.matches("video/(avc|hevc)") || w < 16 || h < 16 || w > 8192 || h > 8192) return 0;
        MediaCodecInfo chip = pick(mime);
        if (chip == null) return 0;
        Session old = now;
        if (old != null) old.close();
        now = new Session(++serial, chip, mime, w, h, old);
        activity.runOnUiThread(() -> {
            view.setVisibility(View.VISIBLE);
            lock(true);
        });
        now.start();
        return now.id;
    }

    private synchronized Session at(int id) {
        return now != null && now.id == id ? now : null;
    }

    /** due : heure d'affichage voulue (ms, horloge nanoTime), 0 pour tout de suite. Renvoie le nombre d'images pas encore décodées, -1 si ce décodeur n'existe plus. */
    int feed(int id, int n, String data, double due) {
        Session s = at(id);
        return s == null || s.over.get() ? -1 : s.feed(n, Base64.decode(data, Base64.DEFAULT), due);
    }

    int pending(int id) {
        Session s = at(id);
        return s == null || s.over.get() ? -1 : s.pending.get();
    }

    /** Images affichées depuis la dernière demande : [[numéro, décodée, affichée], …] en ms (horloge nanoTime). */
    String shown(int id) {
        Session s = at(id);
        return s == null ? "[]" : s.takeRows();
    }

    /** Prévient la page (Nat.shown) dès la prochaine image affichée : elle retire alors l'image fixe qui recouvre la vidéo. */
    void watch(int id) {
        Session s = at(id);
        if (s != null) s.watch.set(true);
    }

    String name(int id) {
        Session s = at(id);
        return s == null ? "" : s.name;
    }

    synchronized void close(int id) {
        if (now != null && now.id == id) now.close();      // gardée en mémoire : la suivante attend qu'elle ait rendu la surface
    }

    /** Emplacement de l'image dans la page, en pixels de l'écran. La surface garde sa taille, on la déplace et on la met à l'échelle : pas de coupure pendant un zoom. */
    void place(double x, double y, double w, double h) {
        if (!(w > 1 && h > 1 && w < 40_000 && h < 40_000 && Math.abs(x) < 40_000 && Math.abs(y) < 40_000)) return;
        activity.runOnUiThread(() -> {
            box = new double[]{x, y, w, h};
            fit();
        });
    }

    private double[] box;

    void fit() {
        if (box == null || view.getWidth() < 1 || view.getHeight() < 1) return;
        view.setTranslationX((float) box[0]);
        view.setTranslationY((float) box[1]);
        view.setScaleX((float) (box[2] / view.getWidth()));
        view.setScaleY((float) (box[3] / view.getHeight()));
    }

    /** Fenêtre refermée : la surface disparaît, et la dernière image avec elle. */
    synchronized void hide() {
        if (now != null) now.close();
        activity.runOnUiThread(() -> {
            synchronized (this) {
                if (now != null && !now.over.get()) return;     // rouverte entre-temps
            }
            view.setVisibility(View.GONE);
            lock(false);
        });
    }

    /** Wi-Fi sans mise en veille entre deux paquets, tant qu'une vidéo est affichée. */
    private void lock(boolean on) {
        try {
            if (wifi == null) {
                wifi = ((WifiManager) activity.getApplicationContext().getSystemService(Context.WIFI_SERVICE)).createWifiLock(WifiManager.WIFI_MODE_FULL_LOW_LATENCY, "hover:video");
                wifi.setReferenceCounted(false);
            }
            if (on) wifi.acquire();
            else if (wifi.isHeld()) wifi.release();
        } catch (RuntimeException e) {
            // pas de Wi-Fi ou droit refusé : ce n'est qu'un confort
        }
    }

    // ---- surface ----
    @Override
    public void surfaceCreated(SurfaceHolder h) {
        ready = true;
        synchronized (this) {
            notifyAll();
        }
    }

    @Override
    public void surfaceChanged(SurfaceHolder h, int format, int w, int hh) {
        fit();
    }

    /** Application cachée ou fenêtre refermée. Le décodeur ne doit plus toucher à la surface après ce retour. */
    @Override
    public void surfaceDestroyed(SurfaceHolder h) {
        ready = false;
        Session s;
        synchronized (this) {
            s = now;
        }
        if (s == null) return;
        boolean lost = !s.over.get();
        s.close();
        try {
            s.join(500);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        if (lost) tell("Nat.lost(" + s.id + ")");
    }

    private void tell(String js) {
        activity.runOnUiThread(() -> {
            if (!activity.isDestroyed()) web.evaluateJavascript("try{" + js + "}catch(e){}", null);
        });
    }

    void destroy() {
        Session s;
        synchronized (this) {
            s = now;
        }
        if (s != null) s.close();
        lock(false);
    }

    // ---- puce ----
    private static boolean low(MediaCodecInfo i, String mime) {
        return i.getCapabilitiesForType(mime).isFeatureSupported(MediaCodecInfo.CodecCapabilities.FEATURE_LowLatency);
    }

    /** Décodeur matériel, de préférence celui qui annonce le mode faible latence. */
    private static MediaCodecInfo pick(String mime) {
        MediaCodecInfo best = null;
        for (MediaCodecInfo i : new MediaCodecList(MediaCodecList.REGULAR_CODECS).getCodecInfos()) {
            if (i.isEncoder() || !i.isHardwareAccelerated()) continue;
            for (String t : i.getSupportedTypes()) {
                if (!t.equalsIgnoreCase(mime) || i.getCapabilitiesForType(t).isFeatureRequired(MediaCodecInfo.CodecCapabilities.FEATURE_SecurePlayback)) continue;
                if (low(i, t)) return i;
                if (best == null) best = i;
            }
        }
        return best;
    }

    private static final class Frame {
        final int n;
        final byte[] data;

        Frame(int n, byte[] data) {
            this.n = n;
            this.data = data;
        }
    }

    /** Un décodeur et ses deux fils : entrée (celui-ci) et sortie. */
    private final class Session extends Thread {
        final int id, w, h;
        final String mime;
        final MediaCodecInfo chip;
        final AtomicBoolean over = new AtomicBoolean(false), watch = new AtomicBoolean(false);
        final AtomicInteger pending = new AtomicInteger(0);
        final LinkedBlockingQueue<Frame> in = new LinkedBlockingQueue<>();
        final Map<Integer, Double> due = new ConcurrentHashMap<>();
        volatile String name = "";
        private Thread before;
        private StringBuilder rows = new StringBuilder();
        private int count = 0;

        Session(int id, MediaCodecInfo chip, String mime, int w, int h, Thread before) {
            super("video-entree");
            this.id = id;
            this.chip = chip;
            this.mime = mime;
            this.w = w;
            this.h = h;
            this.before = before;
            setDaemon(true);
        }

        int feed(int n, byte[] data, double at) {
            if (at > 0) due.put(n, at);
            int p = pending.incrementAndGet();
            in.offer(new Frame(n, data));
            return p;
        }

        void close() {
            over.set(true);
            in.offer(new Frame(-1, null));                     // réveille le fil d'entrée
            synchronized (NativeVideo.this) {
                NativeVideo.this.notifyAll();
            }
        }

        private MediaCodec start(int level) throws Exception {
            MediaCodec m = MediaCodec.createByCodecName(chip.getName());
            try {
                MediaFormat f = MediaFormat.createVideoFormat(mime, w, h);
                if (level > 0) {
                    if (low(chip, mime)) f.setInteger(MediaFormat.KEY_LOW_LATENCY, 1);
                    f.setInteger(MediaFormat.KEY_PRIORITY, 0);
                }
                if (level > 1) {
                    f.setInteger(MediaFormat.KEY_OPERATING_RATE, Short.MAX_VALUE);
                    f.setInteger("vendor.qti-ext-dec-low-latency.enable", 1);          // puces Snapdragon
                    f.setInteger("vendor.qti-ext-dec-picture-order.enable", 1);
                }
                m.configure(f, view.getHolder().getSurface(), null, 0);
                m.start();
                name = m.getName() + " (réglage " + level + ")";
                return m;
            } catch (Exception e) {
                m.release();
                throw e;
            }
        }

        private MediaCodec openCodec() throws Exception {
            for (int level = 2; ; level--) {                   // du plus réglé au plus simple : un téléphone peut refuser un réglage
                try {
                    return start(level);
                } catch (Exception e) {
                    if (level == 0 || over.get() || !ready) throw e;
                }
            }
        }

        @Override
        public void run() {
            MediaCodec codec = null;
            Thread out = null;
            String fault = null;
            try {
                if (before != null) before.join(1500);         // une surface n'accepte qu'un décodeur à la fois
                before = null;
                long until = System.currentTimeMillis() + 3000;
                synchronized (NativeVideo.this) {
                    while (!ready && !over.get()) {
                        long left = until - System.currentTimeMillis();
                        if (left <= 0) throw new IllegalStateException("surface absente");
                        NativeVideo.this.wait(left);
                    }
                }
                if (over.get()) return;
                codec = openCodec();
                final MediaCodec m = codec;
                out = new Thread(() -> drain(m), "video-sortie");
                out.setDaemon(true);
                out.setPriority(Thread.MAX_PRIORITY);
                out.start();
                while (!over.get()) {
                    Frame f = in.poll(500, TimeUnit.MILLISECONDS);
                    if (f == null || f.data == null) continue;
                    int i = -1;
                    for (int k = 0; k < 100 && i < 0 && !over.get(); k++) i = codec.dequeueInputBuffer(10_000);
                    if (over.get()) break;
                    if (i < 0) throw new IllegalStateException("décodeur bloqué");
                    ByteBuffer b = codec.getInputBuffer(i);
                    b.clear();
                    if (b.remaining() < f.data.length) throw new IllegalStateException("image trop grosse");
                    b.put(f.data);
                    codec.queueInputBuffer(i, 0, f.data.length, f.n * 1000L, 0);
                }
            } catch (InterruptedException e) {
                // arrêt demandé
            } catch (Exception e) {
                if (!over.get()) fault = e.getMessage() == null ? e.toString() : e.getMessage();
            } finally {
                over.set(true);
                if (out != null) {
                    try {
                        out.join(500);
                    } catch (InterruptedException e) {
                        // on libère quand même
                    }
                }
                if (codec != null) {
                    try {
                        codec.stop();
                    } catch (IllegalStateException e) {
                        // déjà en erreur
                    }
                    codec.release();
                }
            }
            if (fault != null) tell("Nat.fail(" + id + "," + org.json.JSONObject.quote(fault) + ")");
        }

        /** Sorties du décodeur : chaque image est montrée à son heure ; si plusieurs sont dues, seule la plus récente l'est. */
        private void drain(MediaCodec codec) {
            MediaCodec.BufferInfo info = new MediaCodec.BufferInfo();
            ArrayDeque<double[]> held = new ArrayDeque<>();    // {tampon, numéro, décodée, heure voulue}
            try {
                while (!over.get()) {
                    double t = System.nanoTime() / 1e6;
                    long wait = held.isEmpty() ? 5000 : Math.max(0, Math.min(5000, (long) ((held.peekFirst()[3] - t) * 1000)));
                    int i = codec.dequeueOutputBuffer(info, wait);
                    t = System.nanoTime() / 1e6;
                    if (i >= 0) {
                        int n = (int) (info.presentationTimeUs / 1000);
                        pending.decrementAndGet();
                        Double at = due.remove(n);
                        held.add(new double[]{i, n, t, at == null ? 0 : at});
                        if (held.size() <= MAX_HELD && held.peekFirst()[3] > t) continue;
                    }
                    double[] show = null;
                    while (!held.isEmpty() && (held.peekFirst()[3] <= t || held.size() > MAX_HELD)) {
                        if (show != null) codec.releaseOutputBuffer((int) show[0], false);
                        show = held.pollFirst();
                    }
                    if (show == null) continue;
                    codec.releaseOutputBuffer((int) show[0], System.nanoTime());
                    row((int) show[1], show[2], System.nanoTime() / 1e6);
                    if (watch.getAndSet(false)) tell("Nat.shown(" + id + "," + (int) show[1] + ")");
                }
            } catch (IllegalStateException e) {                // erreur de la puce, ou surface disparue
                if (!over.getAndSet(true)) {
                    in.offer(new Frame(-1, null));
                    if (ready) tell("Nat.fail(" + id + "," + org.json.JSONObject.quote("décodage interrompu : " + e.getMessage()) + ")");
                    else tell("Nat.lost(" + id + ")");
                }
            }
        }

        private synchronized void row(int n, double dec, double shown) {
            if (count > 600) return;                           // la page ne les relève plus
            count++;
            rows.append(rows.length() == 0 ? "[" : ",[").append(n).append(String.format(Locale.ROOT, ",%.2f,%.2f]", dec, shown));
        }

        private synchronized String takeRows() {
            String s = "[" + rows + "]";
            rows = new StringBuilder();
            count = 0;
            return s;
        }
    }
}
