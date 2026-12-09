# water/0 universe sha256:eee856adc0d3bd727f0ed5122f7a6465b3d6e39fc0f3a5eb661802d46e87f861
# read: A 65 kg block slides at 3 m/s on a steel floor.

vec3 := struct<computes>:
    X : float = 0.0
    Y : float = 0.0
    Z : float = 0.0

shape_type := enum:
    Sphere
    Box
    Point
    Plane

shape := struct:
    Type : shape_type = shape_type.Point
    Radius : float = 0.0
    Size : vec3 = vec3{}
    Normal : vec3 = vec3{}
    Offset : float = 0.0

material := struct:
    Name : string = ""
    Density : float = 0.0
    Restitution : float = 0.0
    Friction : float = 0.0

body := struct:
    Id : string = ""
    Static : logic = false
    Mass : float = 0.0
    Position : vec3 = vec3{}
    Velocity : vec3 = vec3{}
    Shape : shape = shape{}
    Material : material = material{}

field_type := enum:
    Gravity
    Fluid

force_field := struct:
    Id : string = ""
    Type : field_type = field_type.Gravity
    G : vec3 = vec3{}
    Medium : string = ""
    Density : float = 0.0
    Viscosity : float = 0.0
    Surface : ?float = false

joint_type := enum:
    Spring
    Rod

joint := struct:
    Id : string = ""
    Type : joint_type = joint_type.Rod
    A : string = ""
    B : string = ""
    Stiffness : float = 0.0
    RestLength : float = 0.0
    Damping : float = 0.0
    Length : float = 0.0

universe := struct:
    Id : string = ""
    Dt : float = 0.0
    TEnd : float = 0.0
    Fields : []force_field = array{}
    Bodies : []body = array{}
    Joints : []joint = array{}

Add(A:vec3, B:vec3)<computes>:vec3 = vec3{X := A.X + B.X, Y := A.Y + B.Y, Z := A.Z + B.Z}

Scale(A:vec3, S:float)<computes>:vec3 = vec3{X := A.X * S, Y := A.Y * S, Z := A.Z * S}

# One velocity-Verlet step under a uniform field G only: the case lean/Water/Verlet.lean proves exact.
FreeStep(B:body, G:vec3, Dt:float)<computes>:body =
    if (B.Static?):
        B
    else:
        body{
            Id := B.Id
            Static := B.Static
            Mass := B.Mass
            Position := Add(B.Position, Add(Scale(B.Velocity, Dt), Scale(G, 0.5 * Dt * Dt)))
            Velocity := Add(B.Velocity, Scale(G, Dt))
            Shape := B.Shape
            Material := B.Material
        }

Step(U:universe, G:vec3)<computes>:universe =
    universe{
        Id := U.Id
        Dt := U.Dt
        TEnd := U.TEnd
        Fields := U.Fields
        Bodies := for (B : U.Bodies) { FreeStep(B, G, U.Dt) }
        Joints := U.Joints
    }

BlueprintG<public>:vec3 = vec3{X := 0.0, Y := 0.0, Z := -9.80665}

Blueprint<public>:universe =
    universe{
        Id := "sha256:eee856adc0d3bd727f0ed5122f7a6465b3d6e39fc0f3a5eb661802d46e87f861"
        Dt := 0.001
        TEnd := 2.0
        Fields := array{
            force_field{Id := "gravity", Type := field_type.Gravity, G := vec3{X := 0.0, Y := 0.0, Z := -9.80665}}
        }
        Bodies := array{
            body{Id := "ground", Static := true, Position := vec3{X := 0.0, Y := 0.0, Z := 0.0}, Velocity := vec3{X := 0.0, Y := 0.0, Z := 0.0}, Shape := shape{Type := shape_type.Plane, Normal := vec3{X := 0.0, Y := 0.0, Z := 1.0}, Offset := 0.0}, Material := material{Name := "steel", Density := 7850.0, Restitution := 0.8, Friction := 0.6}},
            body{Id := "block", Static := false, Mass := 65.0, Position := vec3{X := 0.0, Y := 0.0, Z := 0.204503112113}, Velocity := vec3{X := 4.2397924943839795, Y := 0.0, Z := 0.0}, Shape := shape{Type := shape_type.Box, Size := vec3{X := 0.409006224226, Y := 0.409006224226, Z := 0.409006224226}}, Material := material{Name := "plastic", Density := 950.0, Restitution := 0.7, Friction := 0.35}}
        }
        Joints := array{}
    }
