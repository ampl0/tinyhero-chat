package app.tinyhero;

import android.app.Application;

import androidx.appcompat.app.AppCompatDelegate;

/** Holds the single embedded TinyHero server for the process lifetime. */
public class TinyHeroApp extends Application {
    private TinyServer server;

    @Override
    public void onCreate() {
        super.onCreate();
        String theme = Prefs.getTheme(this);
        int mode = "dark".equals(theme) ? AppCompatDelegate.MODE_NIGHT_YES
                : "light".equals(theme) ? AppCompatDelegate.MODE_NIGHT_NO
                : AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM;
        AppCompatDelegate.setDefaultNightMode(mode);
    }

    public synchronized TinyServer getServer() {
        if (server == null) {
            try {
                server = TinyServer.fromContext(this);
            } catch (Exception e) {
                throw new RuntimeException("Could not init TinyHero server", e);
            }
        }
        return server;
    }
}
