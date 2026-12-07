// What /api/v1/operator/app/* returns (app/api/v1/operator_app.py).
export type Counts = { igm: number; inward: number; port: number; cfs: number; no_be: number; attention: number };

export type AlertItem = {
  id: string;
  kind: string;
  title: string;
  body: string;
  shipment_id: string | null;
  erp_job_no: string;
  status: string;
  at: string;
};

export type Home = {
  name: string;
  role: string;
  sees_all: boolean;
  tracking_on: boolean;
  counts: Counts;
  total: number;
  alerts: AlertItem[];
};

export type ShipmentItem = {
  id: string;
  erp_job_no: string;
  party_name: string;
  mbl_no: string;
  hbl_no: string;
  eta: string | null;
  stage: string;
  group: string;
  igm_no: string;
  igm_date: string | null;
  line_no: string;
  be_no: string;
  needs_be: boolean;
  last_checked_at: string | null;
  be_status: string;
  erp_status: string;
  containers: string[];
};

export type Shipments = { tracking_on: boolean; total: number; items: ShipmentItem[] };
