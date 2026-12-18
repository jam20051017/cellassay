import ij.*;
import ij.process.*;
import ij.process.AutoThresholder;
import java.io.File;

public class ThresholdDump {
    public static void main(String[] a) {
        AutoThresholder.Method[] ms = AutoThresholder.Method.values();
        for (String f : a) {
            ImagePlus imp = IJ.openImage(f);
            String base = new File(f).getName();
            if (imp == null) { System.out.println(base + "\tREAD_FAIL"); continue; }
            ImageProcessor ip = imp.getProcessor().convertToByte(true);
            int[] h = ip.getHistogram();
            StringBuilder sb = new StringBuilder(base);
            for (AutoThresholder.Method m : ms) {
                int t;
                try { t = new AutoThresholder().getThreshold(m, h); }
                catch (Throwable e) { t = -1; }
                sb.append("\t").append(m.name()).append("=").append(t);
            }
            System.out.println(sb);
            imp.flush();
        }
    }
}
