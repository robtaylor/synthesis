module max8 (
    input logic [7:0][11:0] x,
    output logic [11:0] y
);
    always_comb begin
        y = x[0];
        for (int i = 1; i < 8; i++) if (x[i] > y) y = x[i];
    end
endmodule
