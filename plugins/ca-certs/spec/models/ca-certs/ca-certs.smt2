; The part of the model `small-plugins` of before step 6.1 that is `plugins/ca-certs`'s (FORMAL_MODEL.md says how a model is read).

(sections
  "REQUIREMENTS.md: Plugins › ca-certs")

; --- the situation: ca-certs ---------------------------------------------------------------------------------

(declare-const ca Bool)              ; the run's configuration switches ca-certs on
(declare-const ca-dir-ok Bool)       ; install.sh handed over a file of the host's that openssl reads as a certificate
(declare-const ca-junk Bool)         ; … and a file openssl reads as none
; --- the situation: what a plugin is switched on for ------------------------------------------------------------

(declare-const other-stop Bool)
(define-fun stops () Bool (or (and ca (not ca-dir-ok)) other-stop))
(define-fun up () Bool (not stops))   ; the run's container starts

; --- outcomes: (outcome NAME (VALUES) DECIDED-WHEN) -------------------------------------------------------------

(outcome startup (stops) false)                          ; the run stops with an error message at its start

(outcome certificates (installed) false)                 ; the certificates handed over, in the trust stores
(outcome ca-env (bundle) false)                          ; NODE_EXTRA_CA_CERTS, SSL_CERT_FILE, REQUESTS_CA_BUNDLE
(outcome non-certificate (skipped-warned) false)         ; a file handed over that is no certificate

; --- REQUIREMENTS.md: Plugins › ca-certs ------------------------------------------------------------------------

(not-modelled CA-01@9f6a025bde3f "off by default and for every agent: PLG-02 and PLG-08 in the configuration's model")
(clause CA-02@aef8c9543b96 (and ca up) (certificates installed))
(clause CA-03@cdc4a647b4b7 (and ca up) (ca-env bundle))
(clause CA-04@d50d701efa8d (and ca (not ca-dir-ok)) (startup stops))
(clause CA-05@641e09182ecf (and ca ca-junk) (non-certificate skipped-warned))
