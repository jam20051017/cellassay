import ij.*;
import ij.process.*;
import java.util.*;

/** 输出每张图在 ImageJ 全部自动阈值方法下的阈值，用于为实验类型挑选默认方法。 */
public class ThreshProbe {
    public static void main(String[] args) {
        System.setProperty("java.awt.headless", "true");
        AutoThresholder at = new AutoThresholder();
        for (String f : args) {
            ImagePlus imp = IJ.openImage(f);
            if (imp == null) { System.out.println("ERROR\t" + f); continue; }
            ImageProcessor ip = imp.getProcessor().convertToByte(true);
            int[] hist = ip.getHistogram();
            String base = new java.io.File(f).getName();
            StringBuilder sb = new StringBuilder(base);
            for (AutoThresholder.Method m : AutoThresholder.Method.values()) {
                sb.append('\t').append(m.name()).append('=').append(at.getThreshold(m, hist));
            }
            System.out.println(sb);
        }
    }
}
