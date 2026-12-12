package app.tinyhero;

import android.app.Activity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Bundle;
import android.widget.Button;
import android.widget.ImageView;
import android.widget.TextView;
import android.widget.Toast;

import java.util.List;

/**
 * Native control screen: start/stop the embedded server, see every address
 * (Wi-Fi/hotspot/VPN/USB), scan-to-connect QR, open the chat UI (WebView).
 */
public class MainActivity extends Activity {
    private TinyServer server;
    private TextView statusText;
    private TextView addressText;
    private TextView addressesText;
    private Button toggleBtn;
    private Button openChatBtn;
    private ImageView qrImage;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        server = ((TinyHeroApp) getApplication()).getServer();
        statusText = findViewById(R.id.statusText);
        addressText = findViewById(R.id.addressText);
        addressesText = findViewById(R.id.addressesText);
        toggleBtn = findViewById(R.id.toggleBtn);
        openChatBtn = findViewById(R.id.openChatBtn);
        qrImage = findViewById(R.id.qrImage);

        toggleBtn.setOnClickListener(v -> {
            if (server.isRunning()) {
                server.stop();
                Toast.makeText(this, "Server stopped", Toast.LENGTH_SHORT).show();
            } else {
                int p = server.start(8787);
                if (p < 0) {
                    Toast.makeText(this, "Could not bind a port — try again", Toast.LENGTH_LONG).show();
                } else {
                    Toast.makeText(this, "TinyHero running on port " + p, Toast.LENGTH_SHORT).show();
                }
            }
            refreshUi();
        });
        openChatBtn.setOnClickListener(v -> {
            if (server.isRunning()) startActivity(new Intent(this, ChatActivity.class));
        });
        addressText.setOnClickListener(v -> {
            String url = server.isRunning() ? IpUtil.primaryUrl(server.getPort()) : IpUtil.primaryUrl(8787);
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("TinyHero URL", url));
            Toast.makeText(this, "Copied " + url, Toast.LENGTH_SHORT).show();
        });
        refreshUi();
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshUi(); // hotspot/Wi-Fi address may have changed
    }

    private void refreshUi() {
        boolean running = server.isRunning();
        int port = running ? server.getPort() : 8787;
        String primary = IpUtil.primaryUrl(port);

        statusText.setText(running ? ("● Server running — port " + port) : "Server stopped");
        statusText.setTextColor(getColor(running ? R.color.th_ok : R.color.th_error));
        toggleBtn.setText(running ? "Stop server" : "Start server");
        openChatBtn.setEnabled(running);
        addressText.setText(running ? primary : "Tap Start server — other devices join by URL or QR.");

        List<String[]> urls = IpUtil.urls(port);
        StringBuilder sb = new StringBuilder();
        for (String[] u : urls) {
            sb.append(u[2]).append("  ·  ").append(u[1]).append('\n');
        }
        addressesText.setText(sb.toString().trim());

        try {
            qrImage.setImageBitmap(renderQr(primary));
        } catch (Exception e) {
            qrImage.setImageBitmap(null);
        }
    }

    private Bitmap renderQr(String text) {
        boolean[][] m = QrCode.encode(text);
        int quiet = 4;
        int modules = m.length + quiet * 2;
        int target = 720;
        int cell = Math.max(1, target / modules);
        int size = cell * modules;
        Bitmap bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888);
        int[] pixels = new int[size * size];
        java.util.Arrays.fill(pixels, Color.WHITE);
        for (int y = 0; y < m.length; y++) {
            for (int x = 0; x < m[y].length; x++) {
                if (!m[y][x]) continue;
                int px = (x + quiet) * cell, py = (y + quiet) * cell;
                for (int dy = 0; dy < cell; dy++) {
                    int row = (py + dy) * size + px;
                    for (int dx = 0; dx < cell; dx++) pixels[row + dx] = Color.BLACK;
                }
            }
        }
        bmp.setPixels(pixels, 0, size, 0, 0, size, size);
        return bmp;
    }
}
