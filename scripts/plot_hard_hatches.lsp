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

(defun cpv2-isolate-hatch-styles (layer-name frame-layer styles / doc layers layer ss index entity data)
  (setq cpv2-hatch-originals nil
        doc (vla-get-ActiveDocument (vlax-get-acad-object))
        layers (vla-get-Layers doc)
        ss (ssget "_X" (list (cons 0 "HATCH") (cons 8 layer-name))))
  (vlax-for layer layers
    (vl-catch-all-apply 'vla-put-LayerOn (list layer (if (or (= (strcase (vla-get-Name layer)) (strcase layer-name)) (= (strcase (vla-get-Name layer)) (strcase frame-layer))) :vlax-true :vlax-false))))
  (if ss
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq entity (ssname ss index)
              data (entget entity))
        (setq cpv2-hatch-originals (cons (cons entity data) cpv2-hatch-originals))
        (if (member (cpv2-hatch-style-key data) styles)
          (entmod (cpv2-set-entity-visible data T))
          (entmod (cpv2-set-entity-visible data nil)))
        (setq index (1+ index)))))
  (command "_.REGEN")
  (princ))

(defun cpv2-restore-hatch-styles ()
  (foreach item cpv2-hatch-originals (entmod (cdr item)))
  (setq cpv2-hatch-originals nil)
  (command "_.REGEN")
  (princ))
