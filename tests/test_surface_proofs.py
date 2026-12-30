"""Small formal obligations. An unsatisfiable negation proves only the stated model.

Every proof checks the consistency of its premises; satisfiable countermodels
are asserted too, so removing a premise cannot silently pass a stronger claim.
"""
import unittest
import z3 as z


class Proofs(unittest.TestCase):
    def prove(self, assumptions, claim):
        s=z.Solver()
        s.add(*assumptions)
        self.assertEqual(s.check(),z.sat,s.sexpr())
        s.add(z.Not(claim))
        self.assertEqual(s.check(),z.unsat,s.sexpr())

    def example(self,*conditions):
        s=z.Solver()
        s.add(*conditions)
        self.assertEqual(s.check(),z.sat,s.sexpr())
        return s.model()

    def test_group_evidence_is_unchanged_by_validation_labels(self):
        group,hold,a,b=z.Ints("group hold y alternate")
        def training_view(y):
            return z.If(group==hold,-1,y)
        self.prove([group==hold,a!=b],training_view(a)==training_view(b))

    def test_single_owner_loss_and_split_lower_bound(self):
        # Counts for water/green/pavement in two disjoint cells. Arbitrary
        # numbers of cells follow by the max subadditivity induction step.
        a,b,c,x,y,w=z.Ints("a b c x y w")
        def mx(i,j):return z.If(i>j,i,j)
        def loss(i,j,k):return i+j+k-mx(i,mx(j,k))
        self.prove([u>=0 for u in (a,b,c,x,y,w)],loss(a,b,c)+loss(x,y,w)<=loss(a+x,b+y,c+w))
        self.prove([a>0,b>0,c>=0],loss(a,b,c)>0)
        # If cut strokes drop samples from the denominator the comparison is invalid.
        self.example(a==10,b==1,c==0,x==10,y==0,w==0,
                     loss(x,y,w)==0,loss(a,b,c)>0,a+b+c>x+y+w)

    def test_more_barriers_only_refine_reachability(self):
        # Induction step. R0(x) means the fixed seed is x and x is free.
        # R(n+1)(x) = free(x) & (Rn(x) or Rn of one of its four neighbours).
        p,q=z.Bools("free_before free_after")
        old=[z.Bool("old"+str(i)) for i in range(5)]
        new=[z.Bool("new"+str(i)) for i in range(5)]
        seed=z.Bool("seed")
        self.prove([z.Implies(q,p)],z.Implies(z.And(q,seed),z.And(p,seed)))
        self.prove([z.Implies(q,p),*[z.Implies(b,a) for a,b in zip(old,new)]],
                   z.Implies(z.And(q,z.Or(*new)),z.And(p,z.Or(*old))))

    def test_wavefront_tie_survives_union(self):
        # The nonempty nearest sets of two already reached neighbours have
        # extrema (a,b) and (c,d). Their union is a singleton exactly here.
        a,b,c,d=z.Ints("lo1 hi1 lo2 hi2")
        lo=z.If(a<c,a,c);hi=z.If(b>d,b,d)
        self.prove([1<=a,a<=b,1<=c,c<=d],(lo==hi)==z.And(a==b,b==c,c==d))

    def test_halo_radius_is_sufficient(self):
        # A 4-neighbour step costs one and changes y by at most 1.
        y,x,k,r,lo,hi,d=z.Ints("y x k radius low high delta")
        self.prove([lo<=y,y<hi,0<=k,k<r,z.Abs(x-y)<=k,z.Abs(d)<=1],
                   z.And(z.Abs(x+d-y)<=k+1,lo-r<=x+d,x+d<hi+r))

    def test_new_paint_cannot_overwrite_a_protected_face(self):
        old,new=z.Ints("old new")
        site,inside,opening=z.Bools("site inside verified_opening")
        out=z.If(z.And(site,inside,z.Or(old==0,opening)),new,old)
        self.prove([old>0,new>0,z.Not(opening)],out==old)
        self.prove([z.Not(site)],out==old)
        self.example(old==1,new==2,inside,site,opening,out!=old)

    def test_stroke_codec_separates_white_from_missing(self):
        k,j=z.Ints("material other")
        self.prove([0<=k,k<=255,0<=j,j<=255,k!=j],
                   z.And(k+1>0,k+1<=65535,k+1!=j+1,k+1-1==k))
        # A uint8 addition instead of widening to uint16 would alias unknown and non-seed.
        self.example(k==255,(k+1)%256==0)

    def test_review_is_idempotent_when_bound_and_unambiguous(self):
        old,value=z.Ints("old verified")
        voted=z.Bool("marked")
        def apply(item):return z.If(voted,value,item)
        self.prove([],apply(apply(old))==apply(old))
        # Last-writer wins is order-dependent whenever two answers differ.
        a,b=z.Ints("a b")
        self.example(a==2,b==3,z.If(voted,a,b)!=z.If(voted,b,a))

    def test_accounting_does_not_allow_approval_by_display(self):
        approved,pending,failed,blocked=z.Ints("approved pending failed blocked")
        geo,style,human=z.Bools("geometry style human")
        ok=z.And(approved+pending>0,geo,style,human,pending==0,failed==0,blocked==0)
        self.prove([u>=0 for u in (approved,pending,failed,blocked)]+[ok],
                   z.And(approved>0,pending+failed+blocked==0,geo,style,human))
        self.example(approved==999,pending==1,geo,style,human,z.Not(ok))

    def test_completed_is_weaker_than_success(self):
        n,a,r,e=z.Ints("requested accepted rejected error")
        valid=[n>=0,a>=0,r>=0,e>=0,a+r+e==n]
        self.prove(valid,(a==n)==z.And(r==0,e==0))
        self.example(*valid,n==1,a==0,e==1)
        self.example(*valid,n==1,a==0,r==1)

    def test_equal_observations_cannot_identify_designer_intent(self):
        # The same empty bounded polygon with exactly the same CAD observations
        # can denote a paved pad or a planted island. No total function can be
        # right in both worlds without an additional discriminating observation.
        f=z.Function("classify",z.IntSort(),z.IntSort())
        x,y,a,b=z.Ints("drawing_a drawing_b intention_a intention_b")
        self.prove([x==y,a!=b],z.Or(f(x)!=a,f(y)!=b))
        self.example(x==y,a==1,b==2,f(x)==a,f(y)!=b)

    def test_point_checks_are_not_a_path_certificate(self):
        a,b,c=z.Bools("left middle right")
        self.example(a,c,z.Not(b),z.Not(z.And(a,b,c)))


if __name__=="__main__":
    unittest.main()
