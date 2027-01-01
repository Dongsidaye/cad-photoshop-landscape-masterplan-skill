(vl-load-com)
(vl-catch-all-apply 'vlr-remove-all nil)
(defun UCSOFF () (princ))
(defun GETPFX () "")
(defun END () (princ))

(defun cpv2-write-line (handle values / text)
  (setq text "")
  (foreach value values
    (setq text (strcat text (if (= text "") "" "\t") (vl-princ-to-string value))))
  (write-line text handle))

(defun cpv2-update-point (point bounds / x y xmin ymin xmax ymax)
  (setq x (car point) y (cadr point))
  (if bounds
    (progn
      (setq xmin (min (nth 0 bounds) x)
            ymin (min (nth 1 bounds) y)
            xmax (max (nth 2 bounds) x)
            ymax (max (nth 3 bounds) y))
      (list xmin ymin xmax ymax))
    (list x y x y)))

(defun cpv2-model-filter (layer-name / chars ch)
  ;; In a selection filter the name is a wildcard expression by default.
  (foreach ch (vl-string->list layer-name)
    (if (member ch '(35 64 46 42 63 126 91 93 44 96)) (setq chars (cons 96 chars)))
    (setq chars (cons ch chars)))
  (list (cons 8 (vl-list->string (reverse chars))) (cons 410 "Model")))

(defun cpv2-frame-entity (data bounds / item code center radius)
  (foreach item data
    (setq code (car item))
    (if (or (= code 10) (= code 11))
      (setq bounds (cpv2-update-point (cdr item) bounds))))
  (if (= (cdr (assoc 0 data)) "CIRCLE")
    (progn
      (setq center (cdr (assoc 10 data)) radius (cdr (assoc 40 data)))
      (setq bounds (cpv2-update-point (list (- (car center) radius) (- (cadr center) radius)) bounds))
      (setq bounds (cpv2-update-point (list (+ (car center) radius) (+ (cadr center) radius)) bounds))))
  bounds)

(defun cpv2-frame-bounds (layer-name / ss index data bounds)
  (setq ss (ssget "_X" (cpv2-model-filter layer-name)))
  (if (not ss) nil
    (progn
      (setq index 0 bounds nil)
      (repeat (sslength ss)
        (setq data (entget (ssname ss (float index))))
        ;; Thawing the registration layer does not unhide individual entities.
        ;; Group 60 defaults to visible when absent.
        (if (not (equal (cdr (assoc 60 data)) 1))
          (setq bounds (cpv2-frame-entity data bounds)))
        (setq index (1+ index)))
      bounds)))

(defun cpv2-hatch-records (handle bounds / ss index data pattern solid style)
  (setq ss (ssget "_C" (list (car bounds) (cadr bounds))
                        (list (nth 2 bounds) (nth 3 bounds)) '((0 . "HATCH") (410 . "Model"))))
  (if ss
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq data (entget (ssname ss (float index)))
              pattern (cdr (assoc 2 data))
              solid (cdr (assoc 70 data))
              style (cdr (assoc 75 data)))
        (cpv2-write-line handle (list "HATCH" (cdr (assoc 8 data)) (if pattern pattern "") (if solid solid 0) (if style style 0)))
        (setq index (1+ index)))))
  (if ss (sslength ss) 0))

(defun cpv2-layer-entity-count (layer-name / ss)
  (setq ss (ssget "_X" (cpv2-model-filter layer-name)))
  (if ss (sslength ss) 0))

(defun cpv2-layer-frame-count (layer-name bounds / ss p1 p2 current)
  (setq current (tblsearch "LAYER" layer-name))
  (if (or (not bounds) (< (cdr (assoc 62 current)) 0)
          (/= 0 (logand (cdr (assoc 70 current)) 1))) -1
    (progn
      (setq p1 (list (nth 0 bounds) (nth 1 bounds) 0.0)
            p2 (list (nth 2 bounds) (nth 3 bounds) 0.0)
            ss (ssget "_C" p1 p2 (cpv2-model-filter layer-name)))
      (if ss (sslength ss) 0))))

(defun cpv2-inspect (output-path frame-layer / handle bounds layer-record layer-name layer-flags layer-plot originals hatch-count)
  ;; Preserve input flags. Only the working copy may be thawed for counting.
  (setq layer-record (tblnext "LAYER" T))
  (while layer-record
    (setq originals (cons layer-record originals)
          layer-record (tblnext "LAYER")))
  (command "_.-LAYER" "_Thaw" "*" "_On" "*" "")
  (setq bounds (cpv2-frame-bounds frame-layer))
  ;; Crossing selection depends on the saved viewport. Fit only this frame
  ;; in the disposable drawing so distant objects cannot shrink the site.
  (if (and bounds (< (nth 0 bounds) (nth 2 bounds)) (< (nth 1 bounds) (nth 3 bounds)))
    (progn
      (command "_.ZOOM" "_W" "_non" (list (nth 0 bounds) (nth 1 bounds))
               "_non" (list (nth 2 bounds) (nth 3 bounds)))
      (command "_.ZOOM" "0.95X")
      (command "_.REGEN")))
  (setq handle (open output-path "w"))
  (if bounds (cpv2-write-line handle (append (list "FRAME") bounds)))
  (foreach layer-record (reverse originals)
    (setq layer-name (cdr (assoc 2 layer-record))
          layer-flags (cdr (assoc 70 layer-record))
          layer-plot (cdr (assoc 290 layer-record)))
    (cpv2-write-line handle (list "LAYER" layer-name (if layer-flags layer-flags 0) (if layer-plot layer-plot 1) (cpv2-layer-entity-count layer-name) (cpv2-layer-frame-count layer-name bounds))))
  (if bounds
    (progn
      (setq hatch-count (cpv2-hatch-records handle bounds))
      (cpv2-write-line handle (list "END" (length originals) hatch-count))))
  (close handle)
  (princ))
