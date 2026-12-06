from pyoomph import *
from pyoomph.equations.ALE import *
from pyoomph.equations.navier_stokes import *
from pyoomph.equations.advection_diffusion import *
from pyoomph.meshes.remesher import *
from pyoomph.meshes.zeta import AssignZetaCoordinatesByArclength, AssignZetaCoordinatesByEulerianCoordinate
from pyoomph.output.plotting import MatplotlibPlotter
from matplotlib.patches import ArrowStyle
import sys

class SheetBreakingPlotter(MatplotlibPlotter):
    def define_plot(self):
        pr = cast(SheetBreakingProblem, self.get_problem())
        self.set_view(0, 0, 5, 1.6)
        cb_v = self.add_colorbar("c", cmap="hot_r", position="top left", vmax=1, vmin=0)
        cb_v.invisible = True
        cb_v.Ndisc = 256
        self.add_plot("domain/c", colorbar=cb_v)
        self.add_plot("domain/top", linecolor="black", linewidths=5)
        streamlines = self.add_plot("domain/velocity", mode="streamlines")
        streamlines.linewidths = 5
        streamlines.density = 0.5
        streamlines.arrowstyle = ArrowStyle("-|>", head_length=2.5, head_width=1.3)
        self.add_time_label("top center")


class SheetBreakingMeshPlotter(MatplotlibPlotter):
    def define_plot(self):
        pr = cast(SheetBreakingProblem, self.get_problem())
        self.set_view(0, 0, 5, 1.6)
        self.add_plot("domain")
        self.add_plot("domain/top", linecolor="black", linewidths=5)
        self.add_time_label("top center")

class SheetMeshAxi(GmshTemplate):
    def __init__(self, L0, H0, max_size,
                 interface_factor=8.0, bulk_factor=4.0, min_size=1e-6):
        super().__init__()
        self.L0 = L0
        self.H0 = H0
        self.max_size = max_size
        self.interface_factor = interface_factor   # size = h / interface_factor at the free surface
        self.bulk_factor = bulk_factor             # size = dist / bulk_factor  at the symmetry plane
        self.min_size = min_size
        self.default_resolution = max_size
        self.remesher = RemesherViaRecreation(self)
        self.gmsh_options["Mesh.MeshSizeFromPoints"] = 1

    def mesh_size(self, h):
        return min(max(float(h) / self.interface_factor, self.min_size), self.max_size)

    def define_geometry(self):
        pr = self.get_problem()

        if not pr.is_initialised():
            s = self.max_size
            p00 = self.point(0, 0, size=s)
            pL0 = self.point(self.L0, 0, size=s)
            pLH = self.point(self.L0, self.H0, size=s)
            p0H = self.point(0, self.H0, size=s)
            self.create_lines(p00, "bottom", pL0, "right", pLH, "top", p0H, "left", p00)
            self.plane_surface("bottom", "right", "top", "left", name="domain")

        else:
            iface = pr.get_cached_mesh_data("domain/top")
            x, y = iface.get_coordinates()
            segs, _ = iface.get_interface_line_segments()
            seg = segs[0]                       
            if x[seg[0]] > x[seg[-1]]:
                seg = seg[::-1]
            xi, yi = x[seg], y[seg]

            p00 = self.point(0, 0, size=self.mesh_size(yi[0]))
            pL0 = self.point(self.L0, 0, size=self.mesh_size(yi[-1]))

            pinter = [self.point(x[i], y[i], size=self.mesh_size(y[i])) for i in seg]
            interline = self.spline(pinter, name="top")

            self.line(pinter[0], p00, name="left")     
            self.line(pinter[-1], pL0, name="right")  
            bottom = self.line(p00, pL0, name="bottom") 

            self.plane_surface("bottom", "left", "right", "top", name="domain")

            import gmsh
            fld = gmsh.model.mesh.field

            thickness = fld.add("MathEval")
            fld.setString(thickness, "F", "y/{:f}".format(self.interface_factor))
            restr_interf = fld.add("Restrict")
            fld.setNumber(restr_interf, "InField", thickness)
            fld.setNumbers(restr_interf, "CurvesList", [interline._id])

            dist_to_interf = fld.add("Distance")
            fld.setNumbers(dist_to_interf, "CurvesList", [interline._id])
            bulk_size = fld.add("MathEval")
            fld.setString(bulk_size, "F", "F{:d}/{:f}".format(dist_to_interf, self.bulk_factor))
            restr_bottom = fld.add("Restrict")
            fld.setNumber(restr_bottom, "InField", bulk_size)
            fld.setNumbers(restr_bottom, "CurvesList", [bottom._id])

            cap = fld.add("MathEval")
            fld.setString(cap, "F", "{:f}".format(self.max_size))

            combined = fld.add("Min")
            fld.setNumbers(combined, "FieldsList", [restr_interf, restr_bottom, cap])
            fld.setAsBackgroundMesh(combined)

class SheetBreakingProblem(Problem):
    def __init__(self):
        super().__init__()
        self.Oh = float(sys.argv[1])
        self.Ma = float(sys.argv[2])
        self.Pe = float(sys.argv[3])
        self.rh = float(sys.argv[4])
        self.D = 1 / self.Pe
        self.L0 = 75
        self.H0 = 1.0
        self.max_size = self.L0 / 320
        self.minimum_output = None

    def define_problem(self):
        self.add_mesh(SheetMeshAxi(self.L0, self.H0, self.max_size))
        self.set_coordinate_system("axisymmetric")

        eqs = AdvectionDiffusionEquations(fieldnames="c", wind=var("velocity"),diffusivity=self.D, space="C1")
        eqs += NavierStokesEquations(mass_density=1, dynamic_viscosity=self.Oh)
        eqs += HyperelasticSmoothedMesh()         
        eqs += RemeshWhen(RemeshingOptions())

        eqs += AssignZetaCoordinatesByEulerianCoordinate("x") @ "bottom"
        eqs += AssignZetaCoordinatesByEulerianCoordinate("y") @ "left"
        eqs += AssignZetaCoordinatesByEulerianCoordinate("y") @ "right"
        eqs += AssignZetaCoordinatesByArclength(sort_along_axis="x+") @ "top"

        eqs += AxisymmetryBC() @ "left"
        eqs += NeumannBC(velocity_y=0) @ "bottom"                     
        eqs += DirichletBC(mesh_y=0, velocity_y=0) @ "bottom"         
        eqs += DirichletBC(velocity_x=0, mesh_x=0) @ "left"          
        eqs += DirichletBC(velocity_x=0, mesh_x=self.L0) @ "right"

        sigma = maximum(1 - self.Ma * var("c"), 0.001)
        eqs += NavierStokesFreeSurface(surface_tension=sigma) @ "top"

        eqs += ExtremumObservables(min_h=var("mesh_y")) @ "top"
        eqs += ProjectExpression(proj_n=var("normal"), field_type="vector") @ "top"
        eqs += LocalExpressions(CapillaryStress=sigma * div(var("proj_n"))) @ "top"
        t = vector(-var("normal_y"), var("normal_x"))
        eqs += LocalExpressions(MarangoniStress=dot(grad(sigma), t)) @ "top"
        eqs += TextFileOutput() @ "top"

        xrel, yrel = var("coordinate_x"), var("coordinate_y")
        eqs += InitialCondition(c=expressions.exp(-(xrel ** 2) / (2 * self.rh * self.rh)))
        X, Y = var(["lagrangian_x", "lagrangian_y"])
        eqs += InitialCondition(mesh_y=Y * (1))   
        self.add_equations(eqs @ "domain")

    def get_minimum_thickness(self):
        x_min, h_min = self.get_mesh("domain/top").evaluate_minimum("min_h", return_x=True)[1]
        return float(h_min)

    def thickness_dependent_run(self, epsilon=1e-5, dt_factor=2.0, maxstep=2.0, t_max=None):
        while True:
            t = self.get_current_time()
            h_min = self.get_minimum_thickness()
            print("t=", t, "hmin=", h_min)

            if h_min < epsilon:
                self.output()
                return
            if t_max is not None and float(t) >= t_max:
                self.output()
                return

            dt = dt_factor * h_min
            if dt > maxstep:
                dt = maxstep
            if t_max is not None and float(t) + dt > t_max:
                dt = t_max - float(t)

            self.run(t + dt, outstep=False, maxstep=dt, temporal_error=1, do_not_set_IC=True)
            self.output()

    def output(self, stage="", quiet=None):
        if self.minimum_output is None:
            self.minimum_output = self.create_text_file_output("minimum.txt",header=["t", "x_min", "h_min"])
        x_min, h_min = self.get_mesh("domain/top").evaluate_minimum("min_h", return_x=True)[1]
        self.minimum_output.add_row(self.get_current_time(), x_min, h_min)
        return super().output(stage, quiet)


if __name__ == "__main__":
    with SheetBreakingProblem() as problem:
        problem.DTSF_max_increase_factor = 1.25
        problem.DTSF_min_decrease_factor = 0.75

        problem += MeshFileOutput() @ "domain"
        problem.initialise()
        problem.thickness_dependent_run(epsilon=1e-5, dt_factor=2.0, maxstep=2.0, t_max=500)