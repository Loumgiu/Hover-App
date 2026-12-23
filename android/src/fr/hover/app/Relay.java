package fr.hover.app;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.security.MessageDigest;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/** Relais 127.0.0.1 -> PC, à l'intérieur du téléphone. Android réserve le décodeur vidéo aux pages « sûres » : HTTPS ou adresse locale.
 *  Rien n'est lu ni modifié, et seul le téléphone peut s'y connecter. Quand on connaît l'empreinte du certificat du PC, tout ce qui
 *  sort du téléphone est chiffré et toute autre machine est refusée. Chaque PC a son propre port, fixe : pour la page
 *  ce sont des sites différents, donc l'accès, le style et les réglages d'un PC ne sont jamais visibles d'un autre. */
final class Relay {
    private static final int PORT = 18731;
    private static final java.util.Map<Integer, Relay> ALL = new java.util.HashMap<>();
    final int port;
    private ServerSocket server;
    private volatile String[] hosts = {};
    private volatile String pin;    // empreinte SHA-256 du certificat du PC ; null : PC pas encore à jour, liaison en clair
    private volatile int current;   // adresse qui a répondu en dernier
    private volatile boolean stranger;   // une machine a répondu avec un autre certificat

    private Relay(int port) {
        this.port = port;
    }

    /** Relais du PC rangé à cette place (0, 1, 2…). */
    static synchronized Relay at(int slot) {
        return ALL.computeIfAbsent(slot, k -> new Relay(PORT + k));
    }

    /** Vrai si l'une des adresses accepte une connexion. */
    static boolean reachable(String... h) {
        Relay r = new Relay(0);
        r.hosts = h;
        try {
            close(r.connect());
            return true;
        } catch (IOException e) {
            return false;
        }
    }

    /** Dirige le relais vers ce PC (« hôte:port », la préférée d'abord) ; faux si le port local est indisponible. */
    synchronized boolean target(String fingerprint, String... h) {
        pin = fingerprint == null || fingerprint.isEmpty() ? null : fingerprint;
        stranger = false;
        hosts = h;
        current = 0;
        if (server != null && !server.isClosed()) return true;
        try {
            server = new ServerSocket();
            server.setReuseAddress(true);
            server.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), port), 50);
        } catch (IOException e) {
            server = null;
            return false;
        }
        final ServerSocket s = server;
        daemon(() -> {
            while (!s.isClosed()) {
                try {
                    Socket c = s.accept();
                    daemon(() -> serve(c));
                } catch (IOException e) {
                    close(s);
                }
            }
        });
        return true;
    }

    String host() {
        String[] h = hosts;
        return h.length == 0 ? "" : h[Math.min(current, h.length - 1)];
    }

    /** Vrai si la dernière machine jointe n'était pas le PC associé. */
    boolean stranger() {
        return stranger;
    }

    /** Chiffre la connexion, et n'accepte que le certificat dont on connaît l'empreinte. */
    private Socket secure(Socket plain, String host, int port, String expected) throws IOException {
        X509TrustManager only = new X509TrustManager() {
            @Override
            public void checkClientTrusted(X509Certificate[] chain, String type) throws CertificateException {
                throw new CertificateException("inattendu");
            }

            @Override
            public void checkServerTrusted(X509Certificate[] chain, String type) throws CertificateException {
                try {
                    StringBuilder b = new StringBuilder();
                    for (byte x : MessageDigest.getInstance("SHA-256").digest(chain[0].getEncoded())) b.append(String.format("%02x", x));
                    if (!b.toString().equals(expected)) {
                        stranger = true;
                        throw new CertificateException("ce n'est pas le PC associé");
                    }
                } catch (java.security.NoSuchAlgorithmException e) {
                    throw new CertificateException(e);
                }
            }

            @Override
            public X509Certificate[] getAcceptedIssuers() {
                return new X509Certificate[0];
            }
        };
        try {
            SSLContext context = SSLContext.getInstance("TLS");
            context.init(null, new TrustManager[]{only}, null);
            SSLSocket s = (SSLSocket) context.getSocketFactory().createSocket(plain, host, port, true);
            plain.setSoTimeout(5000);
            s.startHandshake();
            plain.setSoTimeout(0);
            stranger = false;
            return s;
        } catch (java.security.GeneralSecurityException e) {
            throw new IOException(e);
        }
    }

    /** Essaie l'adresse en cours puis les autres : Tailscale coupé, on passe par le Wi-Fi, et inversement. */
    private Socket connect() throws IOException {
        String[] all = hosts;
        String expected = pin;
        int first = current;
        IOException last = new IOException("aucune adresse");
        for (int i = 0; i < all.length; i++) {
            int k = (first + i) % all.length, sep = all[k].lastIndexOf(':');
            Socket s = new Socket();
            try {
                s.setTcpNoDelay(true);
                String name = all[k].substring(0, sep);
                int to = Integer.parseInt(all[k].substring(sep + 1));
                s.connect(new InetSocketAddress(name, to), all.length > 1 ? 3000 : 5000);
                Socket ready = expected == null ? s : secure(s, name, to, expected);
                if (hosts == all) current = k;
                return ready;
            } catch (IOException e) {
                last = e;
                close(s);
            }
        }
        throw last;
    }

    private void serve(Socket client) {
        try {
            client.setTcpNoDelay(true);
            Socket pc = connect();
            daemon(() -> copy(client, pc));
            copy(pc, client);
        } catch (IOException e) {
            close(client);
        }
    }

    private static void copy(Socket from, Socket to) {
        byte[] buf = new byte[65536];
        try {
            InputStream in = from.getInputStream();
            OutputStream out = to.getOutputStream();
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
        } catch (IOException e) {
            // connexion coupée d'un côté : on ferme l'autre
        } finally {
            close(from);
            close(to);
        }
    }

    private static void daemon(Runnable r) {
        Thread t = new Thread(r, "relais");
        t.setDaemon(true);
        t.start();
    }

    private static void close(java.io.Closeable c) {
        try {
            c.close();
        } catch (IOException e) {
            // déjà fermé
        }
    }
}
