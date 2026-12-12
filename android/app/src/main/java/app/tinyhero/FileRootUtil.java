package app.tinyhero;

import java.io.File;
import java.util.Map;

/**
 * Pure folder-root resolution (no Android APIs — JVM unit-tested).
 * Modes: "app" (private app folder), "public" (whole phone storage,
 * needs all-files access), "custom" (user-chosen folder path).
 */
public final class FileRootUtil {
    private FileRootUtil() {}

    /**
     * Convert a SAF document id ("primary:Documents/x", "<uuid>:Music/y",
     * or a raw path) to a real filesystem path using volumeId -> base path.
     * Returns null for unknown volumes.
     */
    public static String documentIdToPath(String docId, Map<String, String> volumeRoots) {
        if (docId == null || docId.isEmpty()) return null;
        if (docId.startsWith("/")) return docId;
        int colon = docId.indexOf(':');
        if (colon < 0) return null;
        String volume = docId.substring(0, colon);
        String rel = docId.substring(colon + 1);
        while (rel.startsWith("/")) rel = rel.substring(1);
        String base = volumeRoots == null ? null : volumeRoots.get(volume);
        if (base == null) {
            if ("primary".equals(volume)) base = "/storage/emulated/0";
            else return null;
        }
        return rel.isEmpty() ? base : base + "/" + rel;
    }

    public static File resolveRoot(String mode, File appDir, File externalDir,
                                   String customPath, boolean allFilesGranted) {
        if ("public".equals(mode) && allFilesGranted && externalDir != null) {
            return externalDir;
        }
        if ("custom".equals(mode) && customPath != null && !customPath.trim().isEmpty()) {
            return new File(customPath.trim());
        }
        return appDir;
    }
}
