import { apiClient } from "./client";

// --- Bond Documents: the three-form pack for a warehoused import (bond_documents.py).
// What never changes per shipment comes from the customer's bonded-warehouse profile, what the
// job knows comes from the job, and the handful that exists nowhere else is typed and kept on
// the job - see the backend module's own docstring.

export interface BondProfile {
  id: string;
  consignee_key: string;
  warehouse_code: string;
  branch_label: string;
  importer_name: string;
  warehouse_address: string;
  licence_no: string;
  licence_date: string;
  iec_no: string;
  bond_no: string;
  bond_date: string;
  bond_section: string;
  request_section: string;
  transfer_section: string;
  bond_year: string;
  cfs_name: string;
  insurance_policy: string;
  insurance_valid_to: string;
  space_cert_style: string;
  space_cert_to: string;
  letterhead_footer: string;
  cha_name: string;
  is_active: boolean;
}

export type BondProfileInput = Omit<BondProfile, "id">;

export interface BondJobValues {
  id: string;
  reference: string;
  consignee: string;
  hbl_no: string;
  invoice_no: string;
  invoice_date: string;
  packages: string;
  gross_weight: string;
  gross_weight_unit: string;
  invoice_value: string;
  supplier: string;
  mode: string;
  vessel: string;
  voyage: string;
}

/** The values only the operator can supply - see TYPED_FIELDS in core/bond_documents.py. */
export interface BondTyped {
  be_no: string;
  be_date: string;
  assessable_value: string;
  duty_amount: string;
  description_of_goods: string;
  marks_and_numbers: string;
  warehouse_code: string;
  tb_no: string;
  t_no: string;
  space_cert_ref: string;
  space_cert_date: string;
}

export interface BondPack {
  job: BondJobValues;
  profile: Partial<BondProfile>;
  warehouses: { warehouse_code: string; branch_label: string; importer_name: string }[];
  typed: BondTyped;
  saved_at: string | null;
  saved_by: string | null;
}

export async function getBondPack(jobId: string): Promise<BondPack> {
  const { data } = await apiClient.get<BondPack>(`/jobs/${jobId}/bond-pack`);
  return data;
}

export async function saveBondPack(jobId: string, state: BondTyped): Promise<BondPack> {
  const { data } = await apiClient.put<BondPack>(`/jobs/${jobId}/bond-pack`, { state });
  return data;
}

// --- Master Data: the customer's bonded warehouses (master_data_bond.py).
const BONDED = "/master-data/bonded-warehouses";

export async function listBondProfiles(): Promise<{ profiles: BondProfile[]; customers: string[] }> {
  const { data } = await apiClient.get<{ profiles: BondProfile[]; customers: string[] }>(BONDED);
  return data;
}

export async function createBondProfile(body: BondProfileInput): Promise<BondProfile> {
  const { data } = await apiClient.post<BondProfile>(BONDED, body);
  return data;
}

export async function updateBondProfile(id: string, body: BondProfileInput): Promise<BondProfile> {
  const { data } = await apiClient.put<BondProfile>(`${BONDED}/${id}`, body);
  return data;
}

export async function deactivateBondProfile(id: string): Promise<BondProfile> {
  const { data } = await apiClient.delete<BondProfile>(`${BONDED}/${id}`);
  return data;
}
