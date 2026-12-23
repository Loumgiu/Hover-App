package fr.hover.app;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** Échanges d'association avec le PC (voir app/devices.py). Le code n'est jamais envoyé : chacun prouve qu'il le connaît. */
final class Pairing {
    private Pairing() { }

    /** Même alphabet que le PC ; les confusions courantes de recopie sont corrigées. Null si ce n'est pas un code. */
    static String cleanCode(String s) {
        if (s == null) return null;
        String c = s.toUpperCase(java.util.Locale.ROOT).replaceAll("[\\s-]", "").replace('O', '0').replace('I', '1').replace('L', '1');
        return c.matches("[0-9A-HJKMNP-TV-Z]{12}") ? c : null;
    }

    /** « 100.64.0.1:8000,192.168.1.20:8000 » -> adresses valides, ou null. */
    static String[] cleanHosts(String s) {
        if (s == null) return null;
        String[] hosts = s.trim().split("\\s*,\\s*");
        if (hosts.length > 4) return null;
        for (int i = 0; i < hosts.length; i++) {
            hosts[i] = hosts[i].replaceFirst("^http://", "").replaceFirst("/.*$", "");
            if (!hosts[i].matches("[A-Za-z0-9.-]{1,100}(:[0-9]{1,5})?")) return null;
            if (hosts[i].indexOf(':') < 0) hosts[i] += ":8000";
        }
        return hosts;
    }

    static String mac(String code, String... parts) throws Exception {
        Mac m = Mac.getInstance("HmacSHA256");
        m.init(new SecretKeySpec(code.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        StringBuilder out = new StringBuilder();
        for (byte b : m.doFinal(String.join("|", parts).getBytes(StandardCharsets.UTF_8))) out.append(String.format("%02x", b));
        return out.toString();
    }

    static boolean same(String a, String b) {
        return MessageDigest.isEqual(a.getBytes(StandardCharsets.UTF_8), b.getBytes(StandardCharsets.UTF_8));
    }

    /** Envoie la demande à la première adresse joignable ; renvoie {code HTTP, réponse}. */
    static String[] post(String[] hosts, String json) throws IOException {
        IOException last = new IOException("aucune adresse");
        for (String h : hosts) {
            HttpURLConnection c = (HttpURLConnection) new URL("http://" + h + "/api/pair").openConnection();
            c.setConnectTimeout(3000);
            c.setReadTimeout(8000);
            c.setInstanceFollowRedirects(false);
            c.setRequestMethod("POST");
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            try {
                c.connect();
            } catch (IOException e) {
                last = e;
                continue;
            }
            return exchange(c, json);
        }
        throw last;
    }

    /** Empreinte du certificat annoncée par ce PC, ou null (PC pas à jour, injoignable). */
    static String fingerprint(String host) {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL("http://" + host + "/api/tls").openConnection();
            c.setConnectTimeout(1500);
            c.setReadTimeout(2000);
            c.setInstanceFollowRedirects(false);
            try (InputStream in = c.getResponseCode() == 200 ? c.getInputStream() : null) {
                if (in == null) return null;
                byte[] buf = new byte[256];
                int n = 0, r;
                while (n < buf.length && (r = in.read(buf, n, buf.length - n)) > 0) n += r;
                java.util.regex.Matcher m = java.util.regex.Pattern.compile("\"sha256\":\\s*\"([0-9a-f]{64})\"").matcher(new String(buf, 0, n, StandardCharsets.UTF_8));
                return m.find() ? m.group(1) : null;
            } finally {
                c.disconnect();
            }
        } catch (IOException e) {
            return null;
        }
    }

    private static String[] exchange(HttpURLConnection r, String json) throws IOException {
        try (OutputStream o = r.getOutputStream()) {
            o.write(json.getBytes(StandardCharsets.UTF_8));
        }
        int status = r.getResponseCode();
        ByteArrayOutputStream body = new ByteArrayOutputStream();
        try (InputStream in = status < 400 ? r.getInputStream() : r.getErrorStream()) {
            byte[] buf = new byte[4096];
            int n;
            while (in != null && body.size() < 65536 && (n = in.read(buf)) > 0) body.write(buf, 0, n);
        } finally {
            r.disconnect();
        }
        return new String[]{String.valueOf(status), new String(body.toByteArray(), StandardCharsets.UTF_8)};
    }
}
