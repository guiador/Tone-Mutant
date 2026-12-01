package org.tonemutant.android;

import org.junit.*;
import org.junit.rules.TemporaryFolder;
import java.io.File;
import java.util.*;
import static org.junit.Assert.*;

public class ToneLibraryTest {
    @Rule public TemporaryFolder temp = new TemporaryFolder();

    @Test
    public void saveListLoadAndDeleteWorkSafely() throws Exception {
        ToneLibrary lib = new ToneLibrary(new File(temp.getRoot(), "library"));
        assertTrue(lib.list().isEmpty());
        lib.save("Zeta Piano", "{\"parameters\":[]}");
        lib.save("Alpha Pad", "{\"parameters\":[{\"name\":\"Volume\",\"value\":80}]}");
        assertEquals(Arrays.asList("Alpha Pad", "Zeta Piano"), lib.list());
        assertTrue(lib.load("Alpha Pad").contains("Volume"));
        assertTrue(lib.delete("Zeta Piano"));
        assertEquals(Collections.singletonList("Alpha Pad"), lib.list());
    }

    @Test
    public void rejectsPathTraversalAndInvalidNames() {
        for (String bad : new String[]{"", "   ", "../evil", "a/b", "a\\b", ".hidden", "x:y", "bad*name"}) {
            try {
                ToneLibrary.validateName(bad);
                fail("Should reject: " + bad);
            } catch (IllegalArgumentException expected) {}
        }
    }
}
