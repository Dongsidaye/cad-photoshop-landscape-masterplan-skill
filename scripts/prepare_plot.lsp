(vl-load-com)
(vl-catch-all-apply 'vlr-remove-all nil)

(defun UCSOFF () (princ))
(defun GETPFX () "")
(defun END () (princ))

(defun cpv2-prepare-plot (/ row valid)
  ;; Core Console need not expose a desktop COM document. The plot command
  ;; supplies plot styles and lineweights. Only the DWG copy is modified.
  (command "_.UCS" "_World")
  (command "_.PLAN" "_World")
  (command "_.-LAYER" "_Thaw" "*" "_On" "*" "_Unlock" "*" "")
  (setvar "CLAYER" "0")
  (setq row (tblnext "LAYER" T) valid T)
  (while row
    (if (or (< (cdr (assoc 62 row)) 0)
            (/= (logand (cdr (assoc 70 row)) 1) 0))
      (setq valid nil))
    (setq row (tblnext "LAYER")))
  (if valid (princ "\nCADPS_PREPARED\n"))
  (princ))
