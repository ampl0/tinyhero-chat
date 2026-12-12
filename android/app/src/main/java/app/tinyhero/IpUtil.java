package app.tinyhero;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.NetworkInterface;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.LinkedHashSet;
import java.util.List;

/** Local IPv4 enumeration + scoring (mirrors server.py lan_urls). */
public final class IpUtil {
    private IpUtil() {}

    public static final class Addr {
        public final String ip;
        public final String kind;
        Addr(String ip, String kind) { this.ip = ip; this.kind = kind; }
    }

    static int score(String ip) {
        if (ip.startsWith("192.168.")) return 100;
        if (ip.startsWith("10.")) return 95;
        if (ip.startsWith("172.")) {
            try {
                int second = Integer.parseInt(ip.split("\\.")[1]);
                if (second >= 16 && second <= 31) return 90;
            } catch (Exception ignored) {}
            return 30;
        }
        if (ip.startsWith("100.")) return 60;       // CGNAT / overlay VPN
        if (ip.startsWith("169.254.")) return 40;   // link-local hotspot/cable
        return 10;
    }

    static String kindOf(String ip, String iface) {
        String f = iface == null ? "" : iface.toLowerCase();
        if (f.startsWith("tun") || f.startsWith("ppp") || f.startsWith("wg") || f.contains("ipsec")) {
            return "VPN tunnel — other LAN devices usually cannot reach this";
        }
        if (f.startsWith("rmnet") || f.startsWith("ccmni") || f.startsWith("pdmt") || f.startsWith("rmnet")) {
            return "mobile data — carrier NAT may block inbound";
        }
        return kindOf(ip);
    }

    static String kindOf(String ip) {
        if (ip.startsWith("169.254.")) return "link-local (hotspot / cable)";
        if (ip.startsWith("100.")) return "overlay / VPN";
        if (score(ip) >= 90) return "local network";
        return "network address";
    }

    /** All non-loopback IPv4 addresses, best first. */
    public static List<Addr> list() {
        LinkedHashSet<String> ips = new LinkedHashSet<>();
        java.util.Map<String, String> ifaceKinds = new java.util.LinkedHashMap<>();
        try {
            Enumeration<NetworkInterface> ifs = NetworkInterface.getNetworkInterfaces();
            while (ifs != null && ifs.hasMoreElements()) {
                NetworkInterface ni = ifs.nextElement();
                Enumeration<InetAddress> addrs = ni.getInetAddresses();
                while (addrs.hasMoreElements()) {
                    InetAddress a = addrs.nextElement();
                    if (a instanceof Inet4Address && !a.isLoopbackAddress()) {
                        String ip = a.getHostAddress();
                        if (ip != null && !ifaceKinds.containsKey(ip)) {
                            ifaceKinds.put(ip, kindOf(ip, ni.getName()));
                        }
                        ips.add(ip);
                    }
                }
            }
        } catch (Exception ignored) {}
        List<Addr> out = new ArrayList<>();
        for (String ip : ips) out.add(new Addr(ip, ifaceKinds.getOrDefault(ip, kindOf(ip))));
        out.sort((a, b) -> Integer.compare(score(b.ip), score(a.ip)));
        return out;
    }

    /** URLs in display order: localhost first, then scored LAN addresses. */
    public static List<String[]> urls(int port) {
        List<String[]> out = new ArrayList<>();
        out.add(new String[]{"127.0.0.1", "localhost — always works, no network needed",
                "http://127.0.0.1:" + port + "/"});
        for (Addr a : list()) {
            out.add(new String[]{a.ip, a.kind, "http://" + a.ip + ":" + port + "/"});
        }
        return out;
    }

    /** Best URL for QR display: first non-localhost if present, else localhost. */
    public static String primaryUrl(int port) {
        List<Addr> addrs = list();
        if (!addrs.isEmpty()) return "http://" + addrs.get(0).ip + ":" + port + "/";
        return "http://127.0.0.1:" + port + "/";
    }
}
