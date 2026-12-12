package app.tinyhero;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * Minimal QR encoder: byte mode, ECC level M, versions 1-10, fixed mask 0.
 * Java port of the encoder in the desktop server.py, which was verified
 * bit-exact against Nayuki's reference generator (22 cases, v1-v10).
 * Any mask yields a valid symbol (decoders try all 8); fixed mask keeps
 * this ~150 lines instead of ~1200. Pure Java — unit-testable on the JVM.
 */
public final class QrCode {
    private QrCode() {}

    // version index 1..10 -> {eccPerBlock, numBlocks}
    private static final int[][] ECC = {
            {0, 0}, {10, 1}, {16, 1}, {26, 1}, {18, 2}, {24, 2},
            {16, 4}, {18, 4}, {22, 4}, {22, 5}, {26, 5}};
    private static final int[] TOTAL = {0, 26, 44, 70, 100, 134, 172, 196, 242, 292, 346};
    private static final int[][] ALIGN = {
            {}, {}, {6, 18}, {6, 22}, {6, 26}, {6, 30}, {6, 34},
            {6, 22, 38}, {6, 24, 42}, {6, 26, 46}, {6, 28, 50}};
    private static final int[] REM = {0, 0, 7, 7, 7, 7, 7, 0, 0, 0, 0};

    private static int gfMul(int x, int y) {
        int z = 0;
        for (int i = 7; i >= 0; i--) {
            z = (z << 1) ^ ((z >> 7) * 0x11D);
            if (((y >>> i) & 1) != 0) z ^= x;
        }
        return z;
    }

    private static int[] rsDivisor(int deg) {
        int[] result = new int[deg];
        result[deg - 1] = 1;
        int root = 1;
        for (int i = 0; i < deg; i++) {
            for (int j = 0; j < result.length; j++) {
                result[j] = gfMul(result[j], root);
                if (j + 1 < result.length) result[j] ^= result[j + 1];
            }
            root = gfMul(root, 0x02);
        }
        return result;
    }

    private static int[] rsRemainder(int[] data, int[] div) {
        int[] result = new int[div.length];
        for (int b : data) {
            int factor = (b & 0xFF) ^ result[0];
            System.arraycopy(result, 1, result, 0, result.length - 1);
            result[result.length - 1] = 0;
            for (int i = 0; i < div.length; i++) result[i] ^= gfMul(div[i], factor);
        }
        return result;
    }

    private static int formatBits(int mask) {
        int data = (0b00 << 3) | mask; // ECC M = 00
        int rem = data;
        for (int i = 0; i < 10; i++) rem = (rem << 1) ^ (((rem >>> 9) & 1) * 0x537);
        return ((data << 10) | rem) ^ 0x5412;
    }

    /** Returns rows[y][x] module matrix (true = dark), no quiet zone. */
    public static boolean[][] encode(String text) {
        byte[] raw = text.getBytes(StandardCharsets.UTF_8);
        int v = -1, ecc = 0, nblocks = 0, dataCw = 0;
        for (int cand = 1; cand <= 10; cand++) {
            int e = ECC[cand][0], nb = ECC[cand][1];
            int dc = TOTAL[cand] - e * nb;
            int cap = (dc * 8 - (4 + (cand == 10 ? 16 : 8))) / 8;
            if (raw.length <= cap) {
                v = cand; ecc = e; nblocks = nb; dataCw = dc;
                break;
            }
        }
        if (v < 0) throw new IllegalArgumentException("text too long for QR v10-M byte mode");

        List<Integer> bits = new ArrayList<>();
        put(bits, 0b0100, 4);
        put(bits, raw.length, v == 10 ? 16 : 8);
        for (byte b : raw) put(bits, b & 0xFF, 8);
        int capBits = dataCw * 8;
        put(bits, 0, Math.min(4, capBits - bits.size()));
        while (bits.size() % 8 != 0) bits.add(0);
        int[] codewords = new int[dataCw];
        for (int i = 0; i < bits.size() / 8; i++) {
            int byteVal = 0;
            for (int j = 0; j < 8; j++) byteVal = (byteVal << 1) | bits.get(i * 8 + j);
            codewords[i] = byteVal;
        }
        for (int i = bits.size() / 8; i < dataCw; i++) {
            codewords[i] = ((i - bits.size() / 8) % 2 == 0) ? 0xEC : 0x11;
        }

        int shortLen = dataCw / nblocks;
        int nLong = dataCw % nblocks;
        int[] lens = new int[nblocks];
        for (int i = 0; i < nblocks; i++) lens[i] = shortLen + (i >= nblocks - nLong ? 1 : 0);
        int[] div = rsDivisor(ecc);
        int[][] blocks = new int[nblocks][];
        int[][] eccs = new int[nblocks][];
        int pos = 0;
        for (int i = 0; i < nblocks; i++) {
            blocks[i] = new int[lens[i]];
            System.arraycopy(codewords, pos, blocks[i], 0, lens[i]);
            pos += lens[i];
            eccs[i] = rsRemainder(blocks[i], div);
        }
        List<Integer> finalBits = new ArrayList<>();
        int maxLen = 0;
        for (int l : lens) maxLen = Math.max(maxLen, l);
        for (int i = 0; i < maxLen; i++)
            for (int[] blk : blocks) if (i < blk.length) put(finalBits, blk[i], 8);
        for (int i = 0; i < ecc; i++)
            for (int[] eb : eccs) put(finalBits, eb[i], 8);
        for (int i = 0; i < REM[v]; i++) finalBits.add(0);

        int size = v * 4 + 17;
        // -1 unknown, 0 light, 1 dark
        int[][] m = new int[size][size];
        for (int y = 0; y < size; y++) java.util.Arrays.fill(m[y], -1);
        for (int i = 0; i < size; i++) {           // timing
            setF(m, i, 6, i % 2 == 0); setF(m, 6, i, i % 2 == 0);
        }
        int[][] finders = {{3, 3}, {size - 4, 3}, {3, size - 4}};
        for (int[] c : finders) {
            for (int dy = -4; dy <= 4; dy++) for (int dx = -4; dx <= 4; dx++) {
                int d = Math.max(Math.abs(dx), Math.abs(dy));
                setF(m, c[0] + dx, c[1] + dy, d != 2 && d != 4);
            }
        }
        int[] cen = ALIGN[v];
        if (cen.length > 0) {
            for (int a : cen) for (int b : cen) {
                if ((a == cen[0] && b == cen[0]) || (a == cen[0] && b == cen[cen.length - 1])
                        || (a == cen[cen.length - 1] && b == cen[0])) continue;
                for (int dy = -2; dy <= 2; dy++) for (int dx = -2; dx <= 2; dx++) {
                    setF(m, a + dx, b + dy, Math.max(Math.abs(dx), Math.abs(dy)) != 1);
                }
            }
        }
        // reserve format areas (never timing row/col 6)
        int[] fmtIdx = {0, 1, 2, 3, 4, 5, 7, 8};
        for (int i : fmtIdx) { setF(m, 8, i, false); setF(m, i, 8, false); }
        for (int i = 0; i < 8; i++) { setF(m, size - 1 - i, 8, false); setF(m, 8, size - 1 - i, false); }
        setF(m, 8, size - 8, true); // dark module
        if (v >= 7) {
            for (int y = 0; y < 6; y++) for (int x = 0; x < 3; x++) {
                setF(m, size - 11 + x, y, false); setF(m, y, size - 11 + x, false);
            }
        }
        int idx = 0;
        int right = size - 1;
        while (right >= 1) {
            if (right == 6) right = 5;
            boolean upward = ((right + 1) & 2) == 0;
            for (int vert = 0; vert < size; vert++) {
                for (int j = 0; j < 2; j++) {
                    int x = right - j;
                    int y = upward ? size - 1 - vert : vert;
                    if (m[y][x] < 0) {
                        int bit = idx < finalBits.size() ? finalBits.get(idx) : 0;
                        idx++;
                        if ((x + y) % 2 == 0) bit ^= 1; // mask 0
                        m[y][x] = bit;
                    }
                }
            }
            right -= 2;
        }
        int fb = formatBits(0);
        for (int i = 0; i < 6; i++) setF(m, 8, i, bitAt(fb, i));
        setF(m, 8, 7, bitAt(fb, 6)); setF(m, 8, 8, bitAt(fb, 7)); setF(m, 7, 8, bitAt(fb, 8));
        for (int i = 9; i < 15; i++) setF(m, 14 - i, 8, bitAt(fb, i));
        for (int i = 0; i < 8; i++) setF(m, size - 1 - i, 8, bitAt(fb, i));
        for (int i = 8; i < 15; i++) setF(m, 8, size - 15 + i, bitAt(fb, i));
        setF(m, 8, size - 8, true);
        if (v >= 7) {
            int rem = v;
            for (int i = 0; i < 12; i++) rem = (rem << 1) ^ (((rem >>> 11) & 1) * 0x1F25);
            int vb = (v << 12) | rem;
            for (int i = 0; i < 18; i++) {
                boolean bit = bitAt(vb, i);
                setF(m, size - 11 + i % 3, i / 3, bit);
                setF(m, i / 3, size - 11 + i % 3, bit);
            }
        }
        boolean[][] out = new boolean[size][size];
        for (int y = 0; y < size; y++)
            for (int x = 0; x < size; x++) out[y][x] = m[y][x] == 1;
        return out;
    }

    public static String toSvg(String text) {
        boolean[][] rows = encode(text);
        int quiet = 4;
        int n = rows.length + quiet * 2;
        StringBuilder sb = new StringBuilder();
        sb.append("<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 ").append(n).append(' ').append(n)
          .append("\" shape-rendering=\"crispEdges\"><rect width=\"").append(n).append("\" height=\"").append(n)
          .append("\" fill=\"#fff\"/>");
        for (int y = 0; y < rows.length; y++) {
            int x = 0;
            while (x < rows[y].length) {
                if (rows[y][x]) {
                    int x2 = x;
                    while (x2 < rows[y].length && rows[y][x2]) x2++;
                    sb.append("<rect x=\"").append(x + quiet).append("\" y=\"").append(y + quiet)
                      .append("\" width=\"").append(x2 - x).append("\" height=\"1\"/>");
                    x = x2;
                } else x++;
            }
        }
        sb.append("</svg>");
        return sb.toString();
    }

    private static void put(List<Integer> bits, int val, int n) {
        for (int i = n - 1; i >= 0; i--) bits.add((val >>> i) & 1);
    }

    private static boolean bitAt(int bits, int i) {
        return ((bits >>> i) & 1) != 0;
    }

    private static void setF(int[][] m, int x, int y, boolean val) {
        if (x >= 0 && x < m.length && y >= 0 && y < m.length) m[y][x] = val ? 1 : 0;
    }
}
