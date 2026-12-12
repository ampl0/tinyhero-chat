package app.tinyhero;

import android.content.Context;
import android.os.Build;
import android.os.Environment;

import java.io.File;
import java.util.LinkedHashMap;
import java.util.Map;

/** Android-side glue for {@link FileRootUtil}: prefs + storage volumes. */
public final class AndroidFileRoots {
    private AndroidFileRoots() {}

    public static boolean allFilesGranted(Context ctx) {
        if (Build.VERSION.SDK_INT < 30) return true;
        return Environment.isExternalStorageManager();
    }

    public static File resolve(Context ctx) {
        File appDir = new File(ctx.getFilesDir(), "shared-files");
        File external = Environment.getExternalStorageDirectory();
        return FileRootUtil.resolveRoot(
                Prefs.getFilesRootMode(ctx), appDir, external,
                Prefs.getFilesRootCustom(ctx), allFilesGranted(ctx));
    }

    /** volumeId -> base path, for SAF document-id conversion. */
    public static Map<String, String> volumeRoots(Context ctx) {
        Map<String, String> map = new LinkedHashMap<>();
        map.put("primary", Environment.getExternalStorageDirectory().getAbsolutePath());
        try {
            android.os.storage.StorageManager sm =
                    (android.os.storage.StorageManager) ctx.getSystemService(Context.STORAGE_SERVICE);
            if (sm != null && Build.VERSION.SDK_INT >= 30) {
                for (android.os.storage.StorageVolume vol : sm.getStorageVolumes()) {
                    try {
                        String uuid = vol.getUuid();
                        File dir = vol.getDirectory();
                        if (uuid != null && dir != null) map.put(uuid, dir.getAbsolutePath());
                    } catch (Exception ignored) {}
                }
            }
        } catch (Exception ignored) {}
        return map;
    }
}
