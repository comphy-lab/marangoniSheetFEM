from pyoomph import *
from pyoomph.equations.ALE import *
from pyoomph.equations.navier_stokes import *
from pyoomph.meshes.remesher import *
from pyoomph.equations.advection_diffusion import *
from pyoomph.output.plotting import MatplotlibPlotter
from matplotlib.patches import ArrowStyle
import numpy as np

class SheetBreakingPlotter(MatplotlibPlotter):
    def define_plot(self):
        pr=cast(SheetBreakingProblem,self.get_problem())
        self.set_view(-5.0,-1.6,5.0,1.6)
        cb_v=self.add_colorbar("c",cmap="hot_r",position="top left",vmax=1, vmin=0)
        cb_v.invisible=True
        cb_v.Ndisc=256
        cb_v2=self.add_colorbar("velocity",cmap="Blues",position="top left",vmax=1e-5, vmin=0)
        cb_v2.invisible=True
        cb_v2.Ndisc=256
         
        self.add_plot("domain/c",transform=[None, "mirror_y"],colorbar=cb_v)
        self.add_plot("domain/velocity", transform=["mirror_x", "mirror_x_y"], colorbar=cb_v2)
        streamlines=self.add_plot("domain/velocity", mode="streamlines", transform=["mirror_x", "mirror_x_y"], linewidths=2.5, arrowstyle=ArrowStyle("-|>", head_length=2, head_width=1))
        streamlines[0].density=0.5
        streamlines[1].density=0.5
        self.add_plot("domain/top", transform=[None, "mirror_x", "mirror_y", "mirror_x_y"], linecolor="black",linewidths=5)
        self.add_time_label("top center")

        # self.add_text(f"Ma={pr.Ma}, Oh={pr.Oh}",position="top right",bbox=dict(boxstyle='round', facecolor='wheat', alpha=1), textsize=18)

class SheetBreakingMeshPlotter(MatplotlibPlotter):
    def define_plot(self):
        pr=cast(SheetBreakingProblem,self.get_problem())
        self.set_view(-5.0,-1.6,5.0,1.6)
        # self.add_plot("domain")
        # self.add_plot("domain/top",linecolor="black",linewidths=5)
        self.add_time_label("top center")
        
class SheetBreakingProblem(Problem):
    def __init__(self):
        super().__init__()
        self.Oh = 0.1
        self.Ma = float(sys.argv[1])
        self.rh = float(sys.argv[2])
        self.Pe = 1e4
        self.D = 1/self.Pe
        self.L0 = 75
        self.minimum_output=None

    def define_problem(self):
        mesh=RectangularQuadMesh(N=[1200,16],size=[self.L0,1])
        mesh.remesher=Remesher2d(mesh)
        self.add_mesh(mesh)
        self.mesh_mode="tris"
        #self.set_coordinate_system("axisymmetric") 
        eqs=AdvectionDiffusionEquations(fieldnames="c",wind=var("velocity"),diffusivity=self.D,space="C1")
        eqs+=NavierStokesEquations(mass_density=1,dynamic_viscosity=self.Oh) 

        xrel,yrel=var("coordinate_x"),var("coordinate_y")
        eqs+=InitialCondition(c=expressions.exp(-(xrel**2)/(2*self.rh*self.rh)))

        eqs += TemporalErrorEstimator(c=1, velocity=1)
        #eqs+=SpatialErrorEstimator(c=1,velocity=1)

        eqs+=LaplaceSmoothedMesh()
        eqs+=RemeshWhen(RemeshingOptions(max_expansion=1.2, min_expansion=0.8)) 
        eqs+=RemeshMeshSize()@"top/right"
        eqs+=RemeshMeshSize()@"bottom/right"
        eqs+=MeshFileOutput() 
        #eqs+=AxisymmetryBC()@"left"
        eqs+=ExtremumObservables(min_r=var("mesh_y"))@"top"

        eqs+=NeumannBC(velocity_y=0)@"bottom" # symmetry at the bottom
        eqs+=DirichletBC(mesh_y=0,velocity_y=0)@"bottom" # fix the mesh there
        eqs+=DirichletBC(velocity_x=0,mesh_x=0)@"left" # symmetry at the left boundary
        eqs+=DirichletBC(velocity_x=0,mesh_x=self.L0)@"right"
        sigma=maximum(1-self.Ma*var("c"), 0.001)
        eqs+=NavierStokesFreeSurface(surface_tension=sigma)@"top"
        
        eqs+=ProjectExpression(proj_n=var("normal"),field_type="vector")@"top"
        eqs+=LocalExpressions(CapillaryStress=sigma*div(var("proj_n")))@"top"
        t=vector(-var("normal_y"),var("normal_x"))
        eqs+=LocalExpressions(MarangoniStress=dot(grad(sigma),t))@"top"
        eqs+=TextFileOutput()@"top"
        
        X,Y=var(["lagrangian_x","lagrangian_y"])
        eqs+=InitialCondition(mesh_y=Y*(1)) 
        self.add_equations(eqs@"domain")

    def output(self, stage = "", quiet = None):
        if self.minimum_output is None:
            self.minimum_output=self.create_text_file_output("minimum.txt",header=["t","h_min"])
            
        min_z,min_h=self.get_mesh("domain/top").evaluate_minimum("min_r",return_x=True)[1]
        self.minimum_output.add_row(self.get_current_time(),min_h)
        
        if float(min_h) < 1e-2:
            super().output(stage, quiet)
            self.abort_current_run()
            return

        return super().output(stage, quiet)

if __name__=="__main__":
    with SheetBreakingProblem() as problem:
        #problem.plotter = [SheetBreakingPlotter(fileext="png")]

        T_end = 2e2
        N_out = 40
        t0 = 1e-4
        tout = np.geomspace(t0, T_end, N_out)

        first = True
        for t_target in tout:
            kwargs = dict(
                outstep=True,
                maxstep=2,
                temporal_error=0.05,
                spatial_adapt=1,
            )
            if first:
                kwargs["startstep"] = 1e-5
                first = False

            problem.run(float(t_target), **kwargs)
            problem.output()
