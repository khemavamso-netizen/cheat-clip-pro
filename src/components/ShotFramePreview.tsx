import { useEffect, useRef, type CSSProperties, type RefObject } from 'react';
import { drawShotFrame, framingCxAt, framingShotAt, gridStack, type FramingShot } from '../utils/framing';

/**
 * Studio preview of per-shot framing (auto split, smart framing, 2/3/4-speaker presets): every frame of the
 * live player is drawn with the renderer's own geometry (drawShotFrame), so the preview shows exactly the
 * tiles / grid / crop the exported clip will have. Sits on top of the <video>, which keeps playing audio.
 */
export default function ShotFramePreview({ videoRef, shots, clipStart, style }: {
  videoRef: RefObject<HTMLVideoElement | null>;
  shots: FramingShot[];
  clipStart: number;
  style?: CSSProperties;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext('2d');
    if (!canvas || !ctx) return;
    const grid = gridStack(shots);
    let raf = 0;
    const draw = () => {
      const video = videoRef.current;
      if (video && video.readyState >= 2) {
        const t = video.currentTime - clipStart;
        const cx = Math.max(0.08, Math.min(0.92, framingCxAt(shots, t)));
        ctx.fillStyle = '#000';
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        drawShotFrame(ctx, video, framingShotAt(shots, t), cx, grid, canvas.width, canvas.height);
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [videoRef, shots, clipStart]);
  return (
    <canvas
      ref={canvasRef}
      width={540}
      height={960}
      aria-hidden="true"
      style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', pointerEvents: 'none', ...style }}
    />
  );
}
