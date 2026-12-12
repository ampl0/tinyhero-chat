package app.tinyhero;

import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.widget.RadioButton;
import android.widget.TextView;
import android.widget.Toast;

import androidx.activity.result.ActivityResultLauncher;
import androidx.activity.result.contract.ActivityResultContracts;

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
    private boolean suppressRootListener = false;
    private TextView customPathText;
    private TextView filesStatusText;

    private final ActivityResultLauncher<Uri> folderLauncher =
            registerForActivityResult(new ActivityResultContracts.OpenDocumentTree(), uri -> {
                if (uri == null) return;
                try {
                    getContentResolver().takePersistableUriPermission(uri,
                            Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
                } catch (Exception ignored) {}
                String path = null;
                try {
                    String docId = DocumentsContract.getTreeDocumentId(uri);
                    path = FileRootUtil.documentIdToPath(docId, AndroidFileRoots.volumeRoots(this));
                } catch (Exception ignored) {}
                if (path == null) {
                    Toast.makeText(this, "That location can't be used as a shared folder — pick one on internal storage or an SD card.", Toast.LENGTH_LONG).show();
                    return;
                }
                Prefs.setFilesRootCustom(this, path);
                Prefs.setFilesRootMode(this, "custom");
                loadFilesUi();
                applyRoot("Chosen folder");
            });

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
        customPathText = findViewById(R.id.customPathText);
        filesStatusText = findViewById(R.id.filesStatusText);
        loadFilesUi();
        findViewById(R.id.grantAllFilesBtn).setOnClickListener(v -> grantAllFilesAccess());
        findViewById(R.id.chooseFolderBtn).setOnClickListener(v -> {
            try {
                folderLauncher.launch(null);
            } catch (Exception e) {
                Toast.makeText(this, "Folder picker unavailable: " + e.getMessage(), Toast.LENGTH_LONG).show();
            }
        });
        ((RadioButton) findViewById(R.id.rbAppRoot)).setOnCheckedChangeListener((b, checked) -> {
            if (checked && !suppressRootListener) {
                Prefs.setFilesRootMode(this, "app");
                applyRoot("App folder");
            }
        });
        ((RadioButton) findViewById(R.id.rbPublicRoot)).setOnCheckedChangeListener((b, checked) -> {
            if (checked && !suppressRootListener) {
                Prefs.setFilesRootMode(this, "public");
                if (!AndroidFileRoots.allFilesGranted(this)) {
                    Toast.makeText(this, "Whole phone storage needs all-files access — opening system settings…", Toast.LENGTH_LONG).show();
                    grantAllFilesAccess();
                }
                applyRoot("Whole phone storage");
            }
        });
        ((RadioButton) findViewById(R.id.rbCustomRoot)).setOnCheckedChangeListener((b, checked) -> {
            if (checked && !suppressRootListener) {
                Prefs.setFilesRootMode(this, "custom");
                if (Prefs.getFilesRootCustom(this).isEmpty()) {
                    Toast.makeText(this, "Choose a folder first — tap “Choose folder…”", Toast.LENGTH_LONG).show();
                }
                applyRoot("Chosen folder");
            }
        });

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
                    loadFilesUi();
                    applyRoot("App folder");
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

    private void loadFilesUi() {
        if (customPathText == null) return;
        suppressRootListener = true;
        String mode = Prefs.getFilesRootMode(this);
        int id = "public".equals(mode) ? R.id.rbPublicRoot
                : "custom".equals(mode) ? R.id.rbCustomRoot : R.id.rbAppRoot;
        ((RadioButton) findViewById(id)).setChecked(true);
        suppressRootListener = false;
        String custom = Prefs.getFilesRootCustom(this);
        customPathText.setText(custom.isEmpty() ? "No folder chosen yet." : "Folder: " + custom);
        boolean granted = AndroidFileRoots.allFilesGranted(this);
        String access = Build.VERSION.SDK_INT < 30
                ? "Legacy storage model — phone files are browsable."
                : granted ? "All-files access granted ✓"
                : "All-files access NOT granted — Whole phone storage needs it (button above).";
        filesStatusText.setText("Sharing now: " + AndroidFileRoots.resolve(this).getAbsolutePath() + "\n" + access);
    }

    private void applyRoot(String label) {
        TinyServer server = ((TinyHeroApp) getApplication()).getServer();
        java.io.File root = AndroidFileRoots.resolve(this);
        try {
            if (!root.getCanonicalPath().equals(server.getStore().filesRoot.getCanonicalPath())) {
                server.configureFilesRoot(root);
            }
        } catch (Exception ignored) {}
        Toast.makeText(this, label + ": " + root.getAbsolutePath(), Toast.LENGTH_LONG).show();
        loadFilesUi();
    }

    private void grantAllFilesAccess() {
        if (Build.VERSION.SDK_INT < 30) {
            Toast.makeText(this, "On this Android version, file access is granted via storage permissions — already allowed.", Toast.LENGTH_LONG).show();
            return;
        }
        if (android.os.Environment.isExternalStorageManager()) {
            Toast.makeText(this, "All-files access already granted ✓", Toast.LENGTH_SHORT).show();
            loadFilesUi();
            return;
        }
        try {
            Intent intent = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                    Uri.parse("package:" + getPackageName()));
            startActivity(intent);
        } catch (Exception e) {
            try {
                startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,
                        Uri.parse("package:" + getPackageName())));
            } catch (Exception e2) {
                Toast.makeText(this, "Open Android Settings → Apps → TinyHero → All files access.", Toast.LENGTH_LONG).show();
            }
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (customPathText != null) {
            // Returning from the all-files settings screen may have granted access.
            if ("public".equals(Prefs.getFilesRootMode(this)) && AndroidFileRoots.allFilesGranted(this)) {
                applyRoot("Whole phone storage");
            } else {
                loadFilesUi();
            }
        }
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
