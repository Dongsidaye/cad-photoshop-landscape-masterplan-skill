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

(defun cpv2-frame-bounds (layer-name / ss index data item code bounds center radius)
  (setq ss (ssget "_X" (list (cons 8 layer-name))))
  (if (not ss) nil
    (progn
      (setq index 0 bounds nil)
      (repeat (sslength ss)
        (setq data (entget (ssname ss index)))
        (foreach item data
          (setq code (car item))
          (if (or (= code 10) (= code 11))
            (setq bounds (cpv2-update-point (cdr item) bounds))))
        (if (= (cdr (assoc 0 data)) "CIRCLE")
          (progn
            (setq center (cdr (assoc 10 data)) radius (cdr (assoc 40 data)))
            (setq bounds (cpv2-update-point (list (- (car center) radius) (- (cadr center) radius)) bounds))
            (setq bounds (cpv2-update-point (list (+ (car center) radius) (+ (cadr center) radius)) bounds))))
        (setq index (1+ index)))
      bounds)))

(defun cpv2-hatch-records (handle / ss index data pattern solid style)
  (setq ss (ssget "_X" '((0 . "HATCH"))))
  (if ss
    (progn
      (setq index 0)
      (repeat (sslength ss)
        (setq data (entget (ssname ss index))
              pattern (cdr (assoc 2 data))
              solid (cdr (assoc 70 data))
              style (cdr (assoc 75 data)))
        (cpv2-write-line handle (list "HATCH" (cdr (assoc 8 data)) (if pattern pattern "") (if solid solid 0) (if style style 0)))
        (setq index (1+ index))))))

(defun cpv2-layer-entity-count (layer-name / ss)
  (setq ss (ssget "_X" (list (cons 8 layer-name))))
  (if ss (sslength ss) 0))

(defun cpv2-layer-frame-count (layer-name bounds / ss p1 p2)
  (if (not bounds) 0
    (progn
      (setq p1 (list (nth 0 bounds) (nth 1 bounds) 0.0)
            p2 (list (nth 2 bounds) (nth 3 bounds) 0.0)
            ss (ssget "_C" p1 p2 (list (cons 8 layer-name))))
      (if ss (sslength ss) 0))))

(defun cpv2-inspect (output-path frame-layer / handle bounds layer-record layer-name layer-flags layer-plot)
  (setq handle (open output-path "w"))
  (setq bounds (cpv2-frame-bounds frame-layer))
  (if bounds (cpv2-write-line handle (append (list "FRAME") bounds)))
  (setq layer-record (tblnext "LAYER" T))
  (while layer-record
    (setq layer-name (cdr (assoc 2 layer-record))
          layer-flags (cdr (assoc 70 layer-record))
          layer-plot (cdr (assoc 290 layer-record)))
    (cpv2-write-line handle (list "LAYER" layer-name (if layer-flags layer-flags 0) (if layer-plot layer-plot 1) (cpv2-layer-entity-count layer-name) (cpv2-layer-frame-count layer-name bounds)))
    (setq layer-record (tblnext "LAYER")))
  (cpv2-hatch-records handle)
  (close handle)
  (princ))
