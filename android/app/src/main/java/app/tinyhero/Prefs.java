package app.tinyhero;

import android.content.Context;
import android.content.SharedPreferences;

/** User settings (Settings screen + main screen read/write through here). */
public final class Prefs {
    private Prefs() {}

    private static SharedPreferences sp(Context ctx) {
        return ctx.getSharedPreferences("tinyhero_prefs", Context.MODE_PRIVATE);
    }

    public static int getPort(Context ctx) { return sp(ctx).getInt("server_port", 8787); }
    public static void setPort(Context ctx, int port) { sp(ctx).edit().putInt("server_port", port).apply(); }

    public static boolean getAutoStart(Context ctx) { return sp(ctx).getBoolean("auto_start", false); }
    public static void setAutoStart(Context ctx, boolean v) { sp(ctx).edit().putBoolean("auto_start", v).apply(); }

    public static boolean getBypassVpn(Context ctx) { return sp(ctx).getBoolean("bypass_vpn", true); }
    public static void setBypassVpn(Context ctx, boolean v) { sp(ctx).edit().putBoolean("bypass_vpn", v).apply(); }

    public static boolean getOpenInBrowser(Context ctx) { return sp(ctx).getBoolean("open_in_browser", false); }
    public static void setOpenInBrowser(Context ctx, boolean v) { sp(ctx).edit().putBoolean("open_in_browser", v).apply(); }

    /** "system" | "light" | "dark" */
    public static String getTheme(Context ctx) { return sp(ctx).getString("theme", "system"); }
    public static void setTheme(Context ctx, String theme) { sp(ctx).edit().putString("theme", theme).apply(); }

    public static void reset(Context ctx) { sp(ctx).edit().clear().apply(); }
}
