package app.tinyhero;

import android.app.Application;

/** Holds the single embedded TinyHero server for the process lifetime. */
public class TinyHeroApp extends Application {
    private TinyServer server;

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
