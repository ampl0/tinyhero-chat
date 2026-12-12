package app.tinyhero;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import org.junit.Test;

import java.io.File;
import java.util.LinkedHashMap;
import java.util.Map;

public class FileRootUtilTest {
    @Test
    public void documentIdToPathConversions() {
        Map<String, String> volumes = new LinkedHashMap<>();
        volumes.put("primary", "/storage/emulated/0");
        volumes.put("1234-5678", "/storage/1234-5678");
        assertEquals("/storage/emulated/0/Documents/Trip",
                FileRootUtil.documentIdToPath("primary:Documents/Trip", volumes));
        assertEquals("/storage/emulated/0",
                FileRootUtil.documentIdToPath("primary:", volumes));
        assertEquals("/storage/1234-5678/Music",
                FileRootUtil.documentIdToPath("1234-5678:Music", volumes));
        assertEquals("/data/local/tmp/x",
                FileRootUtil.documentIdToPath("/data/local/tmp/x", volumes));
        assertNull(FileRootUtil.documentIdToPath("unknown-vol:foo", volumes));
        assertNull(FileRootUtil.documentIdToPath(null, volumes));
        assertEquals("/storage/emulated/0/DCIM",
                FileRootUtil.documentIdToPath("primary:DCIM", new LinkedHashMap<>()));
    }

    @Test
    public void resolveRootModes() {
        File app = new File("/data/app/files/shared-files");
        File external = new File("/storage/emulated/0");
        assertEquals(app, FileRootUtil.resolveRoot("app", app, external, "/custom/dir", true));
        assertEquals(external, FileRootUtil.resolveRoot("public", app, external, "", true));
        assertEquals(app, FileRootUtil.resolveRoot("public", app, external, "", false));
        assertEquals(new File("/custom/dir"),
                FileRootUtil.resolveRoot("custom", app, external, "/custom/dir", false));
        assertEquals(app, FileRootUtil.resolveRoot("custom", app, external, "  ", false));
        assertEquals(app, FileRootUtil.resolveRoot(null, app, external, null, true));
    }
}
