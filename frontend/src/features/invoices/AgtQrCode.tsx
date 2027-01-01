import { useMemo } from "react";
import QRCode from "qrcode";

export const AGT_QR_BASE_URL = "https://quiosqueagt.minfin.gov.ao/facturacao-eletronica/consultar-fe";

function encodeParam(value: string): string {
  return encodeURIComponent(value.trim()).replace(/%2F/gi, "/");
}

export function agtQrUrl(issuerNif: string, documentNumber: string): string {
  return `${AGT_QR_BASE_URL}?emissor=${encodeParam(issuerNif)}&document=${encodeParam(documentNumber)}`;
}

export default function AgtQrCode({ value, label, className }: { value: string; label: string; className?: string }) {
  const { size, path } = useMemo(() => {
    const { modules } = QRCode.create(value, { errorCorrectionLevel: "M" });
    let d = "";
    for (let y = 0; y < modules.size; y += 1) {
      for (let x = 0; x < modules.size; x += 1) {
        if (modules.get(y, x)) d += `M${x} ${y}h1v1h-1z`;
      }
    }
    return { size: modules.size, path: d };
  }, [value]);

  return (
    <svg className={className} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={label} shapeRendering="crispEdges" data-qr-value={value}>
      <path d={path} fill="#000" />
    </svg>
  );
}
