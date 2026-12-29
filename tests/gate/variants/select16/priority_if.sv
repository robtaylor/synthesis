module select16 (
    input logic [15:0] hot,
    input logic [15:0][7:0] x,
    output logic [7:0] y
);
    always_comb begin
        y = '0;
        for (int i = 15; i >= 0; i--) if (hot[i]) y = x[i];
    end
endmodule
