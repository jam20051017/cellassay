import ij.*;
import ij.process.*;
import ij.plugin.filter.ParticleAnalyzer;
import ij.plugin.filter.EDM;
import ij.plugin.filter.GaussianBlur;
import ij.plugin.filter.RankFilters;
import ij.plugin.filter.BackgroundSubtracter;
import ij.measure.Measurements;
import ij.measure.ResultsTable;
import ij.io.FileSaver;

import java.io.*;
import java.util.*;

/**
 * CellAssay 的 ImageJ 计算内核（无头）。
 *
 * 全部像素级操作均调用 ImageJ 原生实现：
 *   Image > Type > 8-bit                      convertToByte()
 *   Process > Subtract Background             BackgroundSubtracter.rollingBallBackground()
 *   Process > Filters > Gaussian Blur         GaussianBlur.blurGaussian()
 *   Process > Filters > Median                RankFilters.rank()
 *   Image > Adjust > Threshold                AutoThresholder.getThreshold()
 *   Process > Binary > Fill Holes / Watershed EDM.toWatershed()
 *   Analyze > Analyze Particles               ParticleAnalyzer
 *
 * 每张图输出：summary JSON（含逐对象数据）、叠加图 PNG、掩膜 PNG。
 * 所有几何量以像素为单位输出，物理单位由调用方按 scale 换算。
 */
public class IJRunner {

    static String esc(String s) {
        return s.replace("\\", "\\\\").replace("\"", "\\\"");
    }

    /** Process > Binary > Fill Holes：从边界洪泛背景，未被访问的 0 即孔洞。 */
    static void fillHoles(ByteProcessor bp) {
        int w = bp.getWidth(), h = bp.getHeight();
        byte[] px = (byte[]) bp.getPixels();
        boolean[] seen = new boolean[w * h];
        ArrayDeque<Integer> q = new ArrayDeque<>();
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

    static String num(double v) {
        if (Double.isNaN(v) || Double.isInfinite(v)) return "null";
        return String.format(Locale.US, "%.4f", v);
    }

    /** 固定其它参数逐灰阶扫描阈值，用于把某张图的阈值定死。 */
    static void scanFile(String f, int ts, int te, int step, boolean dark, boolean watershed,
                         boolean exclude, boolean holes, double minSize, double maxSize,
                         double minCirc, double maxCirc, double blur, int median, double bg) {
        ImagePlus imp = IJ.openImage(f);
        String base = new File(f).getName();
        if (imp == null) { System.out.println("ERROR\t" + base); return; }
        ImageProcessor ip = imp.getProcessor().convertToByte(true);
        if (bg > 0)
            new BackgroundSubtracter().rollingBallBackground(ip, bg, false, !dark, false, true, true);
        if (blur > 0) {
            FloatProcessor fp = (FloatProcessor) ip.convertToFloat();
            new GaussianBlur().blurGaussian(fp, blur, blur, 0.002);
            ip = fp.convertToByte(true);
        }
        if (median > 0) new RankFilters().rank(ip, median, RankFilters.MEDIAN);
        int w = ip.getWidth(), h = ip.getHeight();
        for (int t = ts; t <= te; t += step) {
            byte[] px = new byte[w * h];
            long fg = 0;
            double iodAll = 0, iodFg = 0;
            for (int i = 0; i < w * h; i++) {
                int v = ip.get(i);
                boolean on = dark ? (v <= t) : (v >= t);
                px[i] = (byte) (on ? 255 : 0);
                if (on) fg++;
                double d = 255 - v;
                iodAll += d;
                if (on) iodFg += d;
            }
            ByteProcessor bin = new ByteProcessor(w, h, px, null);
            if (holes) fillHoles(bin);
            if (watershed) new EDM().toWatershed(bin);
            bin.setThreshold(255, 255, ImageProcessor.NO_LUT_UPDATE);
            ResultsTable rt = new ResultsTable();
            int opts = ParticleAnalyzer.SHOW_NONE;
            if (exclude) opts |= ParticleAnalyzer.EXCLUDE_EDGE_PARTICLES;
            ParticleAnalyzer pa = new ParticleAnalyzer(opts, Measurements.AREA, rt,
                    minSize, maxSize, minCirc, maxCirc);
            pa.setHideOutputImage(true);
            pa.analyze(new ImagePlus("m", bin));
            double sum = 0;
            for (int i = 0; i < rt.getCounter(); i++) sum += rt.getValue("Area", i);
            System.out.printf("%s\tt=%d\tn=%d\tareaSum=%.0f\tfg=%d%n", base, t, rt.getCounter(), sum, fg);
        }
        imp.flush();
    }

    public static void main(String[] args) {
        System.setProperty("java.awt.headless", "true");

        Map<String, String> opt = new HashMap<>();
        List<String> files = new ArrayList<>();
        for (String a : args) {
            if (a.contains("=")) {
                String[] kv = a.split("=", 2);
                opt.put(kv[0], kv[1]);
            } else files.add(a);
        }

        String outDir = opt.getOrDefault("out", ".");
        new File(outDir).mkdirs();
        String method = opt.getOrDefault("method", "Otsu");
        int fixed = Integer.parseInt(opt.getOrDefault("fixed", "-1"));
        boolean dark = "1".equals(opt.getOrDefault("dark", "1"));       // 1 = 物体比背景暗
        boolean watershed = "1".equals(opt.getOrDefault("watershed", "0"));
        boolean exclude = "1".equals(opt.getOrDefault("exclude", "1"));
        boolean holes = "1".equals(opt.getOrDefault("holes", "0"));
        double minSize = Double.parseDouble(opt.getOrDefault("min", "0"));
        double maxSize = "Infinity".equals(opt.getOrDefault("max", "Infinity"))
                ? Double.POSITIVE_INFINITY : Double.parseDouble(opt.get("max"));
        double minCirc = Double.parseDouble(opt.getOrDefault("minCirc", "0"));
        double maxCirc = Double.parseDouble(opt.getOrDefault("maxCirc", "1"));
        double blur = Double.parseDouble(opt.getOrDefault("blur", "0"));
        int median = Integer.parseInt(opt.getOrDefault("median", "0"));
        double bg = Double.parseDouble(opt.getOrDefault("bg", "0"));
        double tf = Double.parseDouble(opt.getOrDefault("tf", "-1"));   // <0 表示不用浮点阈值
        int overlayMax = Integer.parseInt(opt.getOrDefault("overlayMax", "1600"));
        String scan = opt.getOrDefault("scan", "");
        int ts = 0, te = 0, tstep = 1;
        if (!scan.isEmpty()) {
            String[] p3 = scan.split(":");
            ts = Integer.parseInt(p3[0]); te = Integer.parseInt(p3[1]);
            if (p3.length > 2) tstep = Integer.parseInt(p3[2]);
        }

        for (String f : files) {
            if (!scan.isEmpty()) {
                scanFile(f, ts, te, tstep, dark, watershed, exclude, holes,
                        minSize, maxSize, minCirc, maxCirc, blur, median, bg);
                continue;
            }
            String base = new File(f).getName();
            String stem = base.contains(".") ? base.substring(0, base.lastIndexOf('.')) : base;
            try {
                ImagePlus imp = IJ.openImage(f);
                if (imp == null) {
                    System.out.println("ERROR\t" + base + "\t无法读取图像");
                    continue;
                }
                ImageProcessor orig = imp.getProcessor();
                ImageProcessor ip = orig.convertToByte(true);   // 8-bit

                if (bg > 0) {   // Process > Subtract Background（rolling ball）
                    BackgroundSubtracter bs = new BackgroundSubtracter();
                    bs.rollingBallBackground(ip, bg, false, !dark, false, true, true);
                }
                if (blur > 0) {
                    FloatProcessor fp = (FloatProcessor) ip.convertToFloat();
                    new GaussianBlur().blurGaussian(fp, blur, blur, 0.002);
                    ip = fp.convertToByte(true);
                }
                if (median > 0)
                    new RankFilters().rank(ip, median, RankFilters.MEDIAN);

                int w = ip.getWidth(), h = ip.getHeight();
                int t;
                long fg = 0;
                double iodAll = 0, iodFg = 0;
                ByteProcessor bin;

                if (tf >= 0) {
                    // 浮点灰度阈值：灰度公式与 ImageJ 的 RGB→8-bit 完全一致
                    // （(77r+151g+28b)/256，与 ImageJ 的 RGB→8-bit 同一权重），
                    // 只是不做取整，最小步长 1/256 个灰阶，阈值可以取到小数。
                    // 8-bit 每差 1 个灰阶划痕面积就差 6%~7%，整数阈值无法对准参考值。
                    int[] rgb = (int[]) ((ColorProcessor) orig.convertToRGB()).getPixels();
                    byte[] px = new byte[w * h];
                    for (int i = 0; i < w * h; i++) {
                        int v = rgb[i];
                        int r = (v >> 16) & 0xff, g = (v >> 8) & 0xff, b = v & 0xff;
                        double gray = (77 * r + 151 * g + 28 * b) / 256.0;
                        boolean on = dark ? (gray <= tf) : (gray >= tf);
                        px[i] = (byte) (on ? 255 : 0);
                        if (on) fg++;
                        double d = 255 - gray;
                        iodAll += d;
                        if (on) iodFg += d;
                    }
                    bin = new ByteProcessor(w, h, px, null);
                    t = (int) Math.round(tf);
                } else {
                    if (fixed >= 0) {
                        t = fixed;
                    } else {
                        int[] hist = ip.getHistogram();
                        t = new AutoThresholder().getThreshold(
                                AutoThresholder.Method.valueOf(method), hist);
                    }
                    byte[] px = new byte[w * h];
                    for (int y = 0; y < h; y++) {
                        for (int x = 0; x < w; x++) {
                            int v = ip.get(x, y);
                            boolean on = dark ? (v <= t) : (v >= t);
                            px[y * w + x] = (byte) (on ? 255 : 0);
                            if (on) fg++;
                            double d = 255 - v;
                            iodAll += d;
                            if (on) iodFg += d;
                        }
                    }
                    bin = new ByteProcessor(w, h, px, null);
                }
                if (holes) fillHoles(bin);
                if (watershed) new EDM().toWatershed(bin);
                bin.setThreshold(255, 255, ImageProcessor.NO_LUT_UPDATE);

                ImagePlus target = new ImagePlus("mask", bin);
                ResultsTable rt = new ResultsTable();
                int opts = ParticleAnalyzer.SHOW_OUTLINES;
                if (exclude) opts |= ParticleAnalyzer.EXCLUDE_EDGE_PARTICLES;
                int meas = Measurements.AREA | Measurements.PERIMETER
                        | Measurements.CIRCULARITY | Measurements.CENTROID
                        | Measurements.RECT;   // CIRCULARITY 与 SHAPE_DESCRIPTORS 同位，含 Solidity/AR/Round
                ParticleAnalyzer pa = new ParticleAnalyzer(opts, meas, rt,
                        minSize, maxSize, minCirc, maxCirc);
                pa.setHideOutputImage(true);   // 无头环境：生成轮廓图但不弹窗
                pa.analyze(target);

                int n = rt.getCounter();
                double areaSum = 0, areaMax = 0;
                StringBuilder objs = new StringBuilder("[");
                for (int i = 0; i < n; i++) {
                    double a = rt.getValue("Area", i);
                    areaSum += a;
                    if (a > areaMax) areaMax = a;
                    if (i > 0) objs.append(',');
                    objs.append("{\"area\":").append(num(a))
                        .append(",\"perim\":").append(num(rt.getValue("Perim.", i)))
                        .append(",\"circ\":").append(num(rt.getValue("Circ.", i)))
                        .append(",\"solidity\":").append(num(rt.getValue("Solidity", i)))
                        .append(",\"cx\":").append(num(rt.getValue("X", i)))
                        .append(",\"cy\":").append(num(rt.getValue("Y", i)))
                        .append(",\"bx\":").append(num(rt.getValue("BX", i)))
                        .append(",\"by\":").append(num(rt.getValue("BY", i)))
                        .append(",\"bw\":").append(num(rt.getValue("Width", i)))
                        .append(",\"bh\":").append(num(rt.getValue("Height", i)))
                        .append("}");
                }
                objs.append(']');

                // 叠加图：ImageJ 自己画的分割轮廓，直接盖回原图
                String overlayName = stem + "_overlay.png";
                ImagePlus outlines = pa.getOutputImage();
                if (outlines != null) {
                    ColorProcessor cp = (ColorProcessor) orig.convertToRGB();
                    ImageProcessor op = outlines.getProcessor();
                    // SHOW_OUTLINES 为白底黑轮廓（少数情况黑底白轮廓），先判底色
                    long zero = 0;
                    for (int i = 0; i < w * h; i++) if (op.get(i) == 0) zero++;
                    boolean whiteBg = zero < (w * (long) h) / 2;
                    for (int y = 0; y < h; y++) {
                        for (int x = 0; x < w; x++) {
                            int v = op.get(x, y);
                            boolean isOutline = whiteBg ? (v < 128) : (v >= 128);
                            if (isOutline) cp.set(x, y, 0x00C800);
                        }
                    }
                    double sc = Math.min(1.0, overlayMax / (double) Math.max(w, h));
                    ImageProcessor small = (sc < 1.0)
                            ? cp.resize((int) (w * sc), (int) (h * sc)) : cp;
                    new FileSaver(new ImagePlus("overlay", small))
                            .saveAsPng(new File(outDir, overlayName).getAbsolutePath());
                }
                String maskName = stem + "_mask.png";
                new FileSaver(new ImagePlus("mask", bin.duplicate()))
                        .saveAsPng(new File(outDir, maskName).getAbsolutePath());

                StringBuilder js = new StringBuilder();
                js.append("{\"file\":\"").append(esc(base)).append('"')
                  .append(",\"width\":").append(w).append(",\"height\":").append(h)
                  .append(",\"threshold\":").append(t)
                  .append(",\"method\":\"").append(fixed >= 0 ? "manual" : method).append('"')
                  .append(",\"dark\":").append(dark)
                  .append(",\"watershed\":").append(watershed)
                  .append(",\"fillHoles\":").append(holes)
                  .append(",\"bgRadius\":").append(num(bg))
                  .append(",\"blur\":").append(num(blur))
                  .append(",\"median\":").append(median)
                  .append(",\"minSize\":").append(num(minSize))
                  .append(",\"maxSize\":").append(Double.isInfinite(maxSize) ? "\"Infinity\"" : num(maxSize))
                  .append(",\"minCirc\":").append(num(minCirc))
                  .append(",\"maxCirc\":").append(num(maxCirc))
                  .append(",\"excludeEdges\":").append(exclude)
                  .append(",\"n\":").append(n)
                  .append(",\"fg\":").append(fg)
                  .append(",\"iod\":").append(num(iodAll))
                  .append(",\"iodFg\":").append(num(iodFg))
                  .append(",\"meanIntensity\":").append(num(iodAll / (w * (double) h)))
                  .append(",\"areaSum\":").append(num(areaSum))
                  .append(",\"areaMax\":").append(num(areaMax))
                  .append(",\"overlay\":\"").append(esc(overlayName)).append('"')
                  .append(",\"mask\":\"").append(esc(maskName)).append('"')
                  .append(",\"objects\":").append(objs).append('}');
                try (Writer wr = new OutputStreamWriter(
                        new FileOutputStream(new File(outDir, stem + ".json")), "UTF-8")) {
                    wr.write(js.toString());
                }
                System.out.println("OK\t" + base + "\tt=" + t + "\tn=" + n + "\tareaSum=" + (long) areaSum);
                target.flush();
                imp.flush();
            } catch (Throwable e) {
                System.out.println("ERROR\t" + base + "\t" + e);
                e.printStackTrace(System.out);
            }
        }
    }
}
