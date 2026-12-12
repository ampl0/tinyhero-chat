package app.tinyhero;

import android.graphics.Bitmap;
import android.graphics.Color;

/** Renders a QR boolean matrix (from {@link QrCode}) to a scaled Bitmap. */
public final class QrRender {
    private QrRender() {}

    public static Bitmap render(String text, int targetPx) {
        boolean[][] m = QrCode.encode(text);
        int quiet = 4;
        int modules = m.length + quiet * 2;
        int cell = Math.max(1, targetPx / modules);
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
