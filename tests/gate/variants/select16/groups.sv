module select16 (
    input logic [15:0] hot,
    input logic [15:0][7:0] x,
    output logic [7:0] y
);
    logic [3:0] any;
    logic [3:0][7:0] part;
    always_comb begin
        for (int g = 0; g < 4; g++) begin
            any[g] = |hot[4*g +: 4];
            part[g] = '0;
            for (int i = 3; i >= 0; i--) if (hot[4*g+i]) part[g] = x[4*g+i];
        end
        y = any[0] ? part[0] : any[1] ? part[1] : any[2] ? part[2] : part[3];
    end
endmodule
