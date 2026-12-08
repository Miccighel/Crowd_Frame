export interface HitDocument {
  id?: string
  [attribute: string]: unknown
}

export interface HitDocumentParams {
  task_type?: string | null
  allow_back?: boolean | null
  check_gold?: { message?: string | null; jump?: string | null } | null
  reset_jump?: boolean | null
}

/*
 * This interface provides a representation of a single Hit stored on in the Amazon S3 bucket.
 * Each field of such Hit must be mapped to an attribute of this interface.
 */
export interface Hit {

  unit_id: string
  token_input: string
  token_output: string
  documents_number?: number
  documents: HitDocument[]
  documents_params?: Record<string, HitDocumentParams | null> | null

}
