(vl-load-com)

(setq cpv2-hatch-originals nil)

(defun cpv2-hatch-style-key (data / pattern solid style)
  (setq pattern (cdr (assoc 2 data))
        solid (cdr (assoc 70 data))
        style (cdr (assoc 75 data)))
  (strcat (if pattern pattern "") "|solid=" (itoa (if solid solid 0)) "|style=" (itoa (if style style 0))))

(defun cpv2-set-entity-visible (data visible / replacement)
  (setq replacement (if visible 0 1))
  (if (assoc 60 data)
    (subst (cons 60 replacement) (assoc 60 data) data)
    (append data (list (cons 60 replacement)))))

(defun cpv2-isolate-hatch-styles (layer-name frame-layer styles p1 p2 / row layer other ss index entity data visible found valid style)
  (setq cpv2-hatch-originals nil
        valid (/= (strcase layer-name) (strcase frame-layer))
        row (tblnext "LAYER" T))
  (setvar "CLAYER" frame-layer)
  (while row
    (setq layer (cdr (assoc 2 row)))
    (if (not (member (strcase layer) (list (strcase layer-name) (strcase frame-layer))))
      (setq other (cons layer other)))
    (setq row (tblnext "LAYER")))
  (foreach layer other
    (setq entity (tblobjname "LAYER" layer) data (entget entity))
    (entmod (subst (cons 62 (- (abs (cdr (assoc 62 data))))) (assoc 62 data) data))
    (if (>= (cdr (assoc 62 (entget entity))) 0) (setq valid nil)))
  ;; Only visible model entities crossing this same print window can count.
  ;; The other layers are off. Select literally by name below, leaving the
  ;; frame untouched even when the paving layer name contains a wildcard.
  (command "_.ZOOM" "_W" "_non" p1 "_non" p2)
  (command "_.ZOOM" "0.95X")
  (command "_.REGEN")
  (setq ss (ssget "_C" p1 p2 '((410 . "Model"))))
  (if ss
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq entity (ssname ss (float index))
              data (entget entity))
        (if (= (strcase layer-name) (strcase (cdr (assoc 8 data))))
          (progn
            (setq visible (and (= (cdr (assoc 0 data)) "HATCH")
                               (member (cpv2-hatch-style-key data) styles)))
            (setq cpv2-hatch-originals (cons (cons entity data) cpv2-hatch-originals))
            (if visible (setq found (cons (cpv2-hatch-style-key data) found)))
            (if (not (entmod (cpv2-set-entity-visible data visible))) (setq valid nil))
            (if (not (eq (not visible) (equal 1 (cdr (assoc 60 (entget entity)))))) (setq valid nil))))
        (setq index (1+ index)))))
  (command "_.REGEN")
  (foreach style styles (if (not (member style found)) (setq valid nil)))
  (if (and valid found) (princ "\nCADPS_HATCH_ISOLATED\n"))
  (princ))

(defun cpv2-restore-hatch-styles ()
  (foreach item cpv2-hatch-originals (entmod (cdr item)))
  (setq cpv2-hatch-originals nil)
  (command "_.REGEN")
  (princ))
