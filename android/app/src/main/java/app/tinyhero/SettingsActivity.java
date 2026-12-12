package app.tinyhero;

import android.os.Bundle;
import android.widget.RadioButton;
import android.widget.Toast;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.app.AppCompatDelegate;
import androidx.appcompat.widget.Toolbar;

import com.google.android.material.button.MaterialButton;
import com.google.android.material.switchmaterial.SwitchMaterial;
import com.google.android.material.textfield.TextInputEditText;
import com.google.android.material.textfield.TextInputLayout;

import java.util.Objects;

/**
 * Settings: server port (the big one — e.g. 4444 when 8787 is blocked),
 * auto-start, VPN bypass, open-chat target, theme, reset.
 */
public class SettingsActivity extends AppCompatActivity {
    private TextInputLayout portLayout;
    private TextInputEditText portEdit;
    private android.widget.TextView portStatus;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_settings);
        TinyServer server = ((TinyHeroApp) getApplication()).getServer();

        Toolbar toolbar = findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);
        toolbar.setNavigationOnClickListener(v -> finish());

        portLayout = findViewById(R.id.portLayout);
        portEdit = findViewById(R.id.portEdit);
        portStatus = findViewById(R.id.portStatus);
        MaterialButton savePortBtn = findViewById(R.id.savePortBtn);
        SwitchMaterial autoStartSwitch = findViewById(R.id.autoStartSwitch);
        SwitchMaterial bypassSwitch = findViewById(R.id.bypassSwitch);
        MaterialButton resetBtn = findViewById(R.id.resetBtn);
        android.widget.TextView aboutText = findViewById(R.id.aboutText);
        aboutText.setText("TinyHero Android " + TinyServer.VERSION
                + "\nEmbedded offline server · no account · your files stay on this phone.");

        Runnable loadValues = () -> {
            portEdit.setText(String.valueOf(Prefs.getPort(this)));
            autoStartSwitch.setChecked(Prefs.getAutoStart(this));
            bypassSwitch.setChecked(Prefs.getBypassVpn(this));
            ((RadioButton) findViewById(Prefs.getOpenInBrowser(this) ? R.id.rbBrowser : R.id.rbInApp)).setChecked(true);
            String theme = Prefs.getTheme(this);
            int themeId = "light".equals(theme) ? R.id.rbLight : "dark".equals(theme) ? R.id.rbDark : R.id.rbSystem;
            ((RadioButton) findViewById(themeId)).setChecked(true);
            updatePortStatus(server);
        };
        loadValues.run();

        savePortBtn.setOnClickListener(v -> {
            String text = Objects.requireNonNull(portEdit.getText()).toString().trim();
            int newPort;
            try {
                newPort = Integer.parseInt(text);
            } catch (NumberFormatException e) {
                portLayout.setError("Enter a number, e.g. 4444");
                return;
            }
            if (newPort < 1024 || newPort > 65535) {
                portLayout.setError("Use a port between 1024 and 65535");
                return;
            }
            portLayout.setError(null);
            int oldPort = Prefs.getPort(this);
            if (newPort == oldPort && (!server.isRunning() || server.getPort() == newPort)) {
                Toast.makeText(this, "Already using port " + newPort, Toast.LENGTH_SHORT).show();
                return;
            }
            Prefs.setPort(this, newPort);
            if (server.isRunning()) {
                int runningPort = server.getPort();
                server.stop();
                int p = server.start(newPort);
                if (p < 0) {
                    Toast.makeText(this, "Port " + newPort + " is unavailable — reverting to " + runningPort, Toast.LENGTH_LONG).show();
                    Prefs.setPort(this, runningPort);
                    portEdit.setText(String.valueOf(runningPort));
                    server.start(runningPort);
                } else {
                    Toast.makeText(this, "Server restarted on port " + p, Toast.LENGTH_SHORT).show();
                }
            } else {
                Toast.makeText(this, "Port saved: " + newPort + " (applies on next start)", Toast.LENGTH_SHORT).show();
            }
            updatePortStatus(server);
        });

        autoStartSwitch.setOnCheckedChangeListener((b, checked) -> Prefs.setAutoStart(this, checked));
        bypassSwitch.setOnCheckedChangeListener((b, checked) -> {
            Prefs.setBypassVpn(this, checked);
            server.setBypassVpn(checked);
            if (server.isRunning()) {
                int p = server.getPort();
                server.stop();
                int restarted = server.start(p);
                Toast.makeText(this, restarted > 0
                        ? (checked ? "VPN bypass on — server restarted" : "VPN bypass off — server restarted")
                        : "Restart failed — try Stop/Start on the main screen", Toast.LENGTH_LONG).show();
                updatePortStatus(server);
            }
        });

        findViewById(R.id.openRadio).setOnClickListener(v -> { /* radio children handle below */ });
        ((RadioButton) findViewById(R.id.rbInApp)).setOnCheckedChangeListener((b, checked) -> {
            if (checked) Prefs.setOpenInBrowser(this, false);
        });
        ((RadioButton) findViewById(R.id.rbBrowser)).setOnCheckedChangeListener((b, checked) -> {
            if (checked) Prefs.setOpenInBrowser(this, true);
        });

        ((RadioButton) findViewById(R.id.rbSystem)).setOnCheckedChangeListener((b, checked) -> {
            if (checked) applyTheme("system");
        });
        ((RadioButton) findViewById(R.id.rbLight)).setOnCheckedChangeListener((b, checked) -> {
            if (checked) applyTheme("light");
        });
        ((RadioButton) findViewById(R.id.rbDark)).setOnCheckedChangeListener((b, checked) -> {
            if (checked) applyTheme("dark");
        });

        resetBtn.setOnClickListener(v -> new AlertDialog.Builder(this)
                .setTitle("Reset settings?")
                .setMessage("Port returns to 8787, auto-start and browser-open turn off, "
                        + "VPN bypass turns on, theme follows the system. Chats and files are kept.")
                .setPositiveButton("Reset", (d, w) -> {
                    Prefs.reset(this);
                    server.setBypassVpn(true);
                    if (server.isRunning()) {
                        server.stop();
                        server.start(8787);
                    }
                    loadValues.run();
                    applyTheme("system");
                    Toast.makeText(this, "Settings reset", Toast.LENGTH_SHORT).show();
                })
                .setNegativeButton("Cancel", null)
                .show());
    }

    private void applyTheme(String theme) {
        Prefs.setTheme(this, theme);
        int mode = "dark".equals(theme) ? AppCompatDelegate.MODE_NIGHT_YES
                : "light".equals(theme) ? AppCompatDelegate.MODE_NIGHT_NO
                : AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM;
        AppCompatDelegate.setDefaultNightMode(mode);
    }

    private void updatePortStatus(TinyServer server) {
        if (server.isRunning()) {
            portStatus.setText("Running on port " + server.getPort()
                    + ". Saving a new port restarts the server automatically.");
        } else {
            portStatus.setText("Server is stopped. Port " + Prefs.getPort(this) + " will be used on next start.");
        }
    }
}
