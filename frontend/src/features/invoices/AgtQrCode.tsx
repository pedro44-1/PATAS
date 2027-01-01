import { useMemo } from "react";
import QRCode from "qrcode";

export const AGT_QR_BASE_URL = "https://quiosqueagt.minfin.gov.ao/facturacao-eletronica/consultar-fe";

const AGT_QR_VERSION = 4;
const QUIET_ZONE = 4;

function encodeParam(value: string): string {
  return encodeURIComponent(value.trim()).replace(/%2F/gi, "/");
}

export function agtQrUrl(issuerNif: string, documentNumber: string): string {
  return `${AGT_QR_BASE_URL}?emissor=${encodeParam(issuerNif)}&document=${encodeParam(documentNumber)}`;
}

export function createAgtQr(value: string) {
  const segments: QRCode.QRCodeSegment[] = [{ data: new TextEncoder().encode(value), mode: "byte" }];
  const smallest = QRCode.create(segments, { errorCorrectionLevel: "M" });
  // The published AGT URL alone exceeds version 4-M (62 bytes); grow the symbol instead of cutting data.
  return smallest.version < AGT_QR_VERSION ? QRCode.create(segments, { errorCorrectionLevel: "M", version: AGT_QR_VERSION }) : smallest;
}

export default function AgtQrCode({ value, label, className }: { value: string; label: string; className?: string }) {
  const { size, path, version } = useMemo(() => {
    const { modules, version } = createAgtQr(value);
    let d = "";
    for (let y = 0; y < modules.size; y += 1) {
      for (let x = 0; x < modules.size; x += 1) {
        if (modules.get(y, x)) d += `M${x + QUIET_ZONE} ${y + QUIET_ZONE}h1v1h-1z`;
      }
    }
    return { size: modules.size + QUIET_ZONE * 2, path: d, version };
  }, [value]);

  return (
    <svg className={className} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges" data-qr-value={value} data-qr-version={version}>
      <path d={path} fill="#000" />
    </svg>
  );
}
