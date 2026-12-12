package app.tinyhero;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;
import static org.junit.Assert.fail;

import org.junit.Test;

public class QrCodeTest {
    @Test
    public void goldenVectorHelloWorldV1() {
        String[] expected = {
                "111111100110101111111",
                "100000101100101000001",
                "101110100000101011101",
                "101110100011001011101",
                "101110101100101011101",
                "100000100100101000001",
                "111111101010101111111",
                "000000000011100000000",
                "101010100101000010010",
                "101001000110001100010",
                "100010111110110111111",
                "101100011110000010010",
                "101100111000111110100",
                "000000001111010000110",
                "111111100011000110111",
                "100000100111100100001",
                "101110101111001010100",
                "101110100001001110110",
                "101110101010101010101",
                "100000100011000010010",
                "111111101101101100111"};
        boolean[][] m = QrCode.encode("HELLO WORLD");
        assertEquals(expected.length, m.length);
        for (int y = 0; y < expected.length; y++) {
            StringBuilder sb = new StringBuilder();
            for (boolean b : m[y]) sb.append(b ? '1' : '0');
            assertEquals("row " + y, expected[y], sb.toString());
        }
    }

    @Test
    public void sizesByCapacity() {
        assertEquals(21, QrCode.encode(repeat("a", 14)).length);
        assertEquals(25, QrCode.encode(repeat("a", 15)).length);
        assertEquals(45, QrCode.encode(repeat("a", 122)).length);
        assertEquals(57, QrCode.encode(repeat("a", 213)).length);
        try {
            QrCode.encode(repeat("a", 214));
            fail("214 bytes must exceed v10-M capacity");
        } catch (IllegalArgumentException expected) {
            // ok
        }
    }

    @Test
    public void svgRenders() {
        String svg = QrCode.toSvg("http://127.0.0.1:8787/");
        assertTrue(svg.startsWith("<svg"));
        assertTrue(svg.contains("viewBox=\"0 0 33 33\""));
    }

    private static String repeat(String s, int n) {
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < n; i++) sb.append(s);
        return sb.toString();
    }
}
