import ij.*;
import ij.process.*;
import ij.plugin.filter.ParticleAnalyzer;
import ij.plugin.filter.Filler;
import ij.measure.*;

/**
 * 验证 IJRunner 里「自己写的那几行」是否与 ImageJ 原生行为逐像素一致。
 *
 * 1. 阈值二值化：手写 v<=t 的 byte[]  vs  ImageJ 原生 ip.createMask()
 * 2. 填孔洞：手写 BFS  vs  ImageJ 原生 Filler（Process > Binary > Fill Holes）
 * 3. 上面两套 mask 各自喂 ParticleAnalyzer，比 n / areaSum
 */
public class Verify {

    static void fillHolesBFS(ByteProcessor bp) {
        int w = bp.getWidth(), h = bp.getHeight();
        byte[] px = (byte[]) bp.getPixels();
        boolean[] seen = new boolean[w * h];
        java.util.ArrayDeque<Integer> q = new java.util.ArrayDeque<>();
        for (int x = 0; x < w; x++) {
            if (px[x] == 0) q.add(x);
            if (px[(h - 1) * w + x] == 0) q.add((h - 1) * w + x);
        }
        for (int y = 0; y < h; y++) {
            if (px[y * w] == 0) q.add(y * w);
            if (px[y * w + w - 1] == 0) q.add(y * w + w - 1);
        }
        while (!q.isEmpty()) {
            int i = q.poll();
            if (seen[i]) continue;
            seen[i] = true;
            int x = i % w, y = i / w;
            if (x > 0 && px[i - 1] == 0 && !seen[i - 1]) q.add(i - 1);
            if (x < w - 1 && px[i + 1] == 0 && !seen[i + 1]) q.add(i + 1);
            if (y > 0 && px[i - w] == 0 && !seen[i - w]) q.add(i - w);
            if (y < h - 1 && px[i + w] == 0 && !seen[i + w]) q.add(i + w);
        }
        for (int i = 0; i < px.length; i++)
            if (px[i] == 0 && !seen[i]) px[i] = (byte) 255;
    }

    static double[] measure(ByteProcessor bin, double minSize, boolean exclude) {
        bin.setThreshold(255, 255, ImageProcessor.NO_LUT_UPDATE);
        ResultsTable rt = new ResultsTable();
        int opts = ParticleAnalyzer.SHOW_NONE;
        if (exclude) opts |= ParticleAnalyzer.EXCLUDE_EDGE_PARTICLES;
        ParticleAnalyzer pa = new ParticleAnalyzer(opts, Measurements.AREA, rt,
                minSize, Double.POSITIVE_INFINITY, 0.0, 1.0);
        pa.setHideOutputImage(true);
        pa.analyze(new ImagePlus("m", bin));
        double sum = 0;
        for (int i = 0; i < rt.getCounter(); i++) sum += rt.getValue("Area", i);
        return new double[]{rt.getCounter(), sum};
    }

    public static void main(String[] args) {
        System.setProperty("java.awt.headless", "true");
        double minSize = 0.0;
        for (String a : args) if (a.matches("^[0-9.]+$")) minSize = Double.parseDouble(a);

        for (int k = 0; k < args.length; k++) {
            String f = args[k];
            if (f.matches("^[0-9.]+$")) continue;
            ImagePlus imp = IJ.openImage(f);
            if (imp == null) { System.out.println(f + "\tREAD_FAIL"); continue; }
            String base = new java.io.File(f).getName();
            ImageProcessor ip = imp.getProcessor().convertToByte(true);
            int w = ip.getWidth(), h = ip.getHeight();
            int t = new AutoThresholder().getThreshold(AutoThresholder.Method.Default, ip.getHistogram());

            // A: 手写阈值（IJRunner 当前实现）
            byte[] pa_px = new byte[w * h];
            for (int i = 0; i < w * h; i++) pa_px[i] = (byte) ((ip.get(i) & 255) <= t ? 255 : 0);
            ByteProcessor binA = new ByteProcessor(w, h, pa_px, null);

            // B: ImageJ 原生 Threshold + createMask
            ip.setThreshold(0, t, ImageProcessor.NO_LUT_UPDATE);
            ByteProcessor binB = ip.createMask();

            // C: ImageJ 原生 Threshold 面板 Apply 的等价调用 ip.threshold(t)
            ImageProcessor ipT = ip.duplicate();
            ipT.threshold(t);   // Apply 后：前景 0、背景 255
            byte[] tc = (byte[]) ipT.getPixels();

            int diffMask = 0;
            for (int i = 0; i < w * h; i++) if (binA.get(i) != binB.get(i)) diffMask++;
            // ip.threshold(t) 即 ImageJ Threshold 面板点 Apply 的实现：前景改写为 0、背景 255
            int diffApply = 0;
            for (int i = 0; i < w * h; i++) {
                int expect = ((tc[i] & 255) == 0) ? 255 : 0;   // Apply 结果取反后应等于我们的 mask
                if (binA.get(i) != expect) diffApply++;
            }

            // 填孔洞：手写 BFS vs 原生 Filler
            byte[] a1 = (byte[]) binA.getPixels();
            byte[] a2 = a1.clone();
            ByteProcessor binBFS = new ByteProcessor(w, h, a1.clone(), null);
            fillHolesBFS(binBFS);
            ByteProcessor binFiller = new ByteProcessor(w, h, a2.clone(), null);
            Filler fl = new Filler();
            fl.setup("", new ImagePlus("m", binFiller));
            fl.run(binFiller);
            int diffHole = 0;
            for (int i = 0; i < w * h; i++)
                if (binBFS.get(i) != binFiller.get(i)) diffHole++;

            double[] mA = measure(binA, minSize, true);
            double[] mB = measure(new ByteProcessor(w, h, (byte[]) binB.getPixels(), null), minSize, true);
            double[] mHole = measure(binBFS, minSize, true);

            System.out.printf("%s%n", base);
            System.out.printf("  t(Default)=%d  createMask差异=%d  面板Apply差异=%d / %d%n",
                    t, diffMask, diffApply, w * h);
            System.out.printf("  手写v<=t      n=%.0f areaSum=%.0f%n", mA[0], mA[1]);
            System.out.printf("  ImageJ createMask n=%.0f areaSum=%.0f%n", mB[0], mB[1]);
            System.out.printf("  填洞: BFS vs Filler 差异像素=%d  (填洞后 n=%.0f areaSum=%.0f)%n",
                    diffHole, mHole[0], mHole[1]);
            imp.flush();
        }
    }
}
