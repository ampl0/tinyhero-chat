package app.tinyhero;

import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;

import com.google.android.material.button.MaterialButton;

import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Production control screen: hero server card (status pill, primary address,
 * start/stop, open chat, port/settings), tappable address rows (each opens a
 * bottom sheet with QR + Open/Share/Copy + reachability test), primary QR.
 */
public class MainActivity extends AppCompatActivity {
    private TinyServer server;
    private TextView statusPill;
    private TextView primaryAddress;
    private MaterialButton toggleBtn;
    private MaterialButton openChatBtn;
    private MaterialButton portSettingsBtn;
    private LinearLayout addressesContainer;
    private ImageView qrImage;
    private TextView vpnHintText;
    private final ExecutorService bg = Executors.newCachedThreadPool();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        server = ((TinyHeroApp) getApplication()).getServer();

        Toolbar toolbar = findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);

        statusPill = findViewById(R.id.statusPill);
        primaryAddress = findViewById(R.id.primaryAddress);
        toggleBtn = findViewById(R.id.toggleBtn);
        openChatBtn = findViewById(R.id.openChatBtn);
        portSettingsBtn = findViewById(R.id.portSettingsBtn);
        addressesContainer = findViewById(R.id.addressesContainer);
        qrImage = findViewById(R.id.qrImage);
        vpnHintText = findViewById(R.id.vpnHintText);

        toggleBtn.setOnClickListener(v -> {
            if (server.isRunning()) {
                server.stop();
                Toast.makeText(this, "Server stopped", Toast.LENGTH_SHORT).show();
            } else {
                int wanted = Prefs.getPort(this);
                int p = server.start(wanted);
                if (p < 0) {
                    Toast.makeText(this, "Could not bind port " + wanted + " — open Settings and try another (e.g. 4444)", Toast.LENGTH_LONG).show();
                } else {
                    Toast.makeText(this, "TinyHero running on port " + p, Toast.LENGTH_SHORT).show();
                }
            }
            refreshUi();
        });
        openChatBtn.setOnClickListener(v -> openChat());
        portSettingsBtn.setOnClickListener(v -> startActivity(new Intent(this, SettingsActivity.class)));
        primaryAddress.setOnClickListener(v -> showUrlDialog(NetworkUtil.primary(this, currentPort())));
        primaryAddress.setOnLongClickListener(v -> { copyUrl(primaryUrl()); return true; });
        qrImage.setOnClickListener(v -> showUrlDialog(NetworkUtil.primary(this, currentPort())));

        if (Prefs.getAutoStart(this) && !server.isRunning()) {
            server.start(Prefs.getPort(this));
        }
        refreshUi();
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.main_menu, menu);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_settings) {
            startActivity(new Intent(this, SettingsActivity.class));
            return true;
        }
        if (id == R.id.action_share) {
            shareUrl(primaryUrl());
            return true;
        }
        if (id == R.id.action_about) {
            showAbout();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshUi();
    }

    private int currentPort() {
        return server.isRunning() ? server.getPort() : Prefs.getPort(this);
    }

    private String primaryUrl() {
        return NetworkUtil.primary(this, currentPort()).url(currentPort());
    }

    private void openChat() {
        if (!server.isRunning()) return;
        if (Prefs.getOpenInBrowser(this)) {
            openInBrowser("http://127.0.0.1:" + server.getPort() + "/");
        } else {
            startActivity(new Intent(this, ChatActivity.class));
        }
    }

    void openInBrowser(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "No browser found on this device", Toast.LENGTH_LONG).show();
        }
    }

    void shareUrl(String url) {
        Intent send = new Intent(Intent.ACTION_SEND);
        send.setType("text/plain");
        send.putExtra(Intent.EXTRA_SUBJECT, "TinyHero address");
        send.putExtra(Intent.EXTRA_TEXT, url);
        startActivity(Intent.createChooser(send, "Share TinyHero address"));
    }

    void copyUrl(String url) {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("TinyHero URL", url));
        Toast.makeText(this, "Copied " + url, Toast.LENGTH_SHORT).show();
    }

    private void showAbout() {
        new AlertDialog.Builder(this)
                .setTitle("About TinyHero")
                .setMessage("TinyHero " + TinyServer.VERSION + " for Android\n\n"
                        + "This phone is the server: chat and share any file with nearby "
                        + "devices over Wi-Fi, hotspot, or USB — fully offline, no account.\n\n"
                        + "Desktop version: run server.py on a PC (same chat, same files).")
                .setPositiveButton("OK", null)
                .show();
    }

    private void refreshUi() {
        boolean running = server.isRunning();
        int port = currentPort();
        NetworkUtil.Addr primary = NetworkUtil.primary(this, port);

        statusPill.setText(running ? ("● Running · " + port) : "● Stopped");
        statusPill.setBackgroundResource(running ? R.drawable.pill_running : R.drawable.pill_stopped);
        toggleBtn.setText(running ? "Stop server" : "Start server");
        openChatBtn.setEnabled(running);
        openChatBtn.setText(Prefs.getOpenInBrowser(this) ? "Open in browser" : "Open chat");
        primaryAddress.setText(running ? primary.url(port) : ("Port " + port + " — tap Start server"));
        portSettingsBtn.setText("Port " + port + " · Settings");

        // Address rows (tappable -> QR sheet)
        addressesContainer.removeAllViews();
        List<NetworkUtil.Addr> addrs = NetworkUtil.list(this);
        boolean hasVpn = false;
        if (addrs.isEmpty()) {
            addressesContainer.addView(addressRow(new NetworkUtil.Addr(
                    "127.0.0.1", "lo", "This device",
                    "localhost — always works, no network needed", false, 0), port));
        }
        for (NetworkUtil.Addr a : addrs) {
            if (a.isVpn) hasVpn = true;
            addressesContainer.addView(addressRow(a, port));
        }
        if (hasVpn) {
            vpnHintText.setText("A VPN is active on this phone. Devices on your Wi-Fi usually "
                    + "CANNOT reach a VPN address — use the Wi-Fi address above. TinyHero can "
                    + "bypass the VPN for server replies: Settings → “Force LAN connection "
                    + "(bypass VPN)”, then restart the server. You can also disconnect the VPN "
                    + "or split-tunnel this app in your VPN app.");
        } else {
            vpnHintText.setText("Use the same Wi-Fi on both devices, or this phone's hotspot. "
                    + "A VPN address is only reachable from inside that VPN — prefer the Wi-Fi "
                    + "address. On Windows, allow TinyHero/Python through the firewall (Private networks).");
        }

        try {
            qrImage.setImageBitmap(QrRender.render(primary.url(port), 720));
        } catch (Exception e) {
            qrImage.setImageBitmap(null);
        }
    }

    private View addressRow(NetworkUtil.Addr a, int port) {
        View row = LayoutInflater.from(this).inflate(R.layout.row_address, addressesContainer, false);
        ImageView icon = row.findViewById(R.id.addrIcon);
        icon.setImageResource(a.isVpn ? R.drawable.ic_shield : R.drawable.ic_wifi);
        TextView url = row.findViewById(R.id.addrUrl);
        TextView detail = row.findViewById(R.id.addrDetail);
        url.setText(a.url(port));
        detail.setText(a.label + " · " + a.detail);
        if (a.isVpn) detail.setTextColor(getColor(R.color.th_error));
        row.setOnClickListener(v -> showUrlDialog(a));
        row.setOnLongClickListener(v -> { copyUrl(a.url(port)); return true; });
        return row;
    }

    /** Bottom sheet: QR for ONE address + Open / Share / Copy + reachability test. */
    void showUrlDialog(NetworkUtil.Addr addr) {
        int port = currentPort();
        String url = addr.url(port);
        View sheet = LayoutInflater.from(this).inflate(R.layout.dialog_url, null);
        TextView kindLabel = sheet.findViewById(R.id.urlKindLabel);
        TextView title = sheet.findViewById(R.id.urlTitle);
        TextView detail = sheet.findViewById(R.id.urlDetail);
        ImageView qr = sheet.findViewById(R.id.urlQr);
        TextView testResult = sheet.findViewById(R.id.urlTestResult);
        MaterialButton openBtn = sheet.findViewById(R.id.openBtn);
        MaterialButton shareBtn = sheet.findViewById(R.id.shareBtn);
        MaterialButton copyBtn = sheet.findViewById(R.id.copyBtn);

        kindLabel.setText(addr.label.toUpperCase());
        title.setText(url);
        detail.setText(addr.detail + (addr.iface == null || addr.iface.isEmpty() ? "" : "  ·  interface " + addr.iface));
        try {
            qr.setImageBitmap(QrRender.render(url, 760));
        } catch (Exception e) {
            qr.setImageBitmap(null);
            testResult.setText("QR too large to render");
        }
        openBtn.setOnClickListener(v -> openInBrowser(url));
        shareBtn.setOnClickListener(v -> shareUrl(url));
        copyBtn.setOnClickListener(v -> copyUrl(url));

        // Centered modal (not a peek-by-default bottom sheet) so the QR and
        // every action button are always visible without dragging.
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setView(sheet)
                .create();
        dialog.show();

        if (server.isRunning()) {
            testResult.setText("Testing this address from this phone…");
            bg.execute(() -> {
                String tmpResult;
                int tmpColor;
                try (Socket s = new Socket()) {
                    s.connect(new InetSocketAddress(addr.ip, port), 2500);
                    tmpResult = "✓ This phone can reach " + url + " (server is listening)";
                    tmpColor = R.color.th_ok;
                } catch (Exception e) {
                    tmpResult = "✗ This phone can't reach this address (" + e.getClass().getSimpleName()
                            + "). Try the Wi-Fi address, or enable VPN bypass in Settings.";
                    tmpColor = R.color.th_error;
                }
                final String result = tmpResult;
                final int c = getColor(tmpColor);
                runOnUiThread(() -> {
                    testResult.setText(result);
                    testResult.setTextColor(c);
                });
            });
        } else {
            testResult.setText("Server is stopped — start it to test this address.");
        }
    }
}
