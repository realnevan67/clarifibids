export function PortalBanner({ subtitle }: { subtitle: string }) {
  return (
    <>
      <div className="gov-tricolor-bar">
        <div className="gov-stripe-saffron"></div>
        <div className="gov-stripe-white"></div>
        <div className="gov-stripe-green"></div>
      </div>

      <div className="gov-top-header">
        <div className="gov-top-left">
          <span>भारत सरकार | Government of India</span>
          <span>•</span>
          <span>
            राष्ट्रीय सूचना-विज्ञान केंद्र | National Informatics Centre (NIC)
          </span>
        </div>
        <div className="gov-top-right">
          <span>eProcurement System of India (GePNIC)</span>
          <span>•</span>
          <span>{subtitle}</span>
        </div>
      </div>
    </>
  );
}
