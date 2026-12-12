package app.tinyhero;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;

import java.net.Inet4Address;
import java.util.ArrayList;
import java.util.List;

/**
 * Rich local-address listing built from ConnectivityManager networks, so the
 * UI can label each address honestly (Wi-Fi vs VPN tunnel vs mobile data)
 * and pick a sane primary. Falls back to interface enumeration (IpUtil).
 */
public final class NetworkUtil {
    private NetworkUtil() {}

    public static final class Addr {
        public final String ip;
        public final String iface;
        public final String label;      // "Wi-Fi", "VPN tunnel", ...
        public final String detail;     // reachability hint shown in the UI
        public final boolean isVpn;
        public final int score;

        Addr(String ip, String iface, String label, String detail, boolean isVpn, int score) {
            this.ip = ip; this.iface = iface; this.label = label;
            this.detail = detail; this.isVpn = isVpn; this.score = score;
        }

        public String url(int port) { return "http://" + ip + ":" + port + "/"; }
    }

    public static List<Addr> list(Context ctx) {
        List<Addr> out = new ArrayList<>();
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm != null) {
                for (Network network : cm.getAllNetworks()) {
                    NetworkCapabilities caps = cm.getNetworkCapabilities(network);
                    if (caps == null) continue;
                    LinkProperties lp = cm.getLinkProperties(network);
                    if (lp == null) continue;
                    String iface = lp.getInterfaceName() == null ? "" : lp.getInterfaceName();
                    boolean vpn = caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
                    boolean wifi = caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
                    boolean ethernet = caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET);
                    boolean cellular = caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR);
                    String label;
                    String detail;
                    int base;
                    if (vpn) {
                        label = "VPN tunnel";
                        detail = "Only devices inside this VPN can reach it — prefer the Wi-Fi address";
                        base = 10;
                    } else if (wifi) {
                        label = "Wi-Fi";
                        detail = "Reachable from devices on this Wi-Fi / hotspot";
                        base = 100;
                    } else if (ethernet) {
                        label = "Ethernet / USB";
                        detail = "Reachable from devices on this network";
                        base = 95;
                    } else if (cellular) {
                        label = "Mobile data";
                        detail = "Carrier NAT may block incoming connections — a hotspot works better";
                        base = 50;
                    } else {
                        label = "Network";
                        detail = "Local network address";
                        base = 40;
                    }
                    for (LinkAddress la : lp.getLinkAddresses()) {
                        if (!(la.getAddress() instanceof Inet4Address)) continue;
                        if (la.getAddress().isLoopbackAddress()) continue;
                        String ip = la.getAddress().getHostAddress();
                        if (ip == null) continue;
                        boolean dup = false;
                        for (Addr a : out) if (a.ip.equals(ip)) { dup = true; break; }
                        if (!dup) out.add(new Addr(ip, iface, label, detail, vpn, base + privateBonus(ip)));
                    }
                }
            }
        } catch (Exception ignored) {}
        if (out.isEmpty()) {
            for (String[] u : IpUtil.urls(8787)) {
                if (u[0].equals("127.0.0.1")) continue;
                String kind = u[1];
                boolean vpn = kind.contains("VPN");
                String label = vpn ? "VPN tunnel" : kind.contains("mobile") ? "Mobile data" : "Local network";
                String detail = vpn ? "Only devices inside this VPN can reach it — prefer the Wi-Fi address"
                        : kind.contains("mobile") ? "Carrier NAT may block incoming connections"
                        : "Reachable from devices on this network";
                out.add(new Addr(u[0], "", label, detail, vpn, vpn ? 10 : 60));
            }
        }
        out.sort((a, b) -> Integer.compare(b.score, a.score));
        return out;
    }

    private static int privateBonus(String ip) {
        if (ip.startsWith("192.168.")) return 5;
        if (ip.startsWith("10.")) return 4;
        if (ip.startsWith("172.")) return 3;
        return 0;
    }

    /** Best address for QR/other devices: first non-VPN Wi-Fi/Ethernet, else first, else localhost. */
    public static Addr primary(Context ctx, int port) {
        List<Addr> list = list(ctx);
        for (Addr a : list) {
            if (!a.isVpn && (a.label.equals("Wi-Fi") || a.label.equals("Ethernet / USB"))) return a;
        }
        for (Addr a : list) if (!a.isVpn) return a;
        if (!list.isEmpty()) return list.get(0);
        return new Addr("127.0.0.1", "lo", "This device", "localhost — always works, no network needed", false, 0);
    }

    public static boolean hasVpn(Context ctx) {
        for (Addr a : list(ctx)) if (a.isVpn) return true;
        return false;
    }

    /** A Wi-Fi/Ethernet network to bind this process to (bypassing a VPN default route). */
    public static Network findNonVpnNetwork(ConnectivityManager cm) {
        if (cm == null) return null;
        try {
            for (Network n : cm.getAllNetworks()) {
                NetworkCapabilities caps = cm.getNetworkCapabilities(n);
                if (caps == null) continue;
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue;
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                        || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) {
                    return n;
                }
            }
        } catch (Exception ignored) {}
        return null;
    }
}
