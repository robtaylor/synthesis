module max8 (
    input logic [7:0][11:0] x,
    output logic [11:0] y
);
    logic [7:0] wins;
    always_comb begin
        y = '0;
        for (int i = 0; i < 8; i++) begin
            wins[i] = 1'b1;
            for (int j = 0; j < 8; j++) if (j < i) wins[i] &= x[i] > x[j]; else if (j > i) wins[i] &= x[i] >= x[j];
            y |= {12{wins[i]}} & x[i];
        end
    end
endmodule
