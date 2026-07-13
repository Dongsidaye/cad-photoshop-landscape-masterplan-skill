(vl-load-com)
(vl-catch-all-apply 'vlr-remove-all nil)

(defun UCSOFF () (princ))
(defun GETPFX () "")
(defun END () (princ))

(defun cpv2-prepare-plot (/ doc layers layer layout)
  (setq doc (vla-get-ActiveDocument (vlax-get-acad-object))
        layers (vla-get-Layers doc)
        layout (vla-get-ActiveLayout doc))
  (vl-catch-all-apply 'vla-put-PlotWithLineweights (list layout :vlax-false))
  (vl-catch-all-apply 'vla-put-PlotWithPlotStyles (list layout :vlax-true))
  (vl-catch-all-apply 'vla-put-ActiveLayer (list doc (vla-Item layers "0")))
  (vlax-for layer layers
    (vl-catch-all-apply 'vla-put-LayerOn (list layer :vlax-true))
    (if (/= (strcase (vla-get-Name layer)) "0")
      (vl-catch-all-apply 'vla-put-Freeze (list layer :vlax-false))))
  (princ))
