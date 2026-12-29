module ones (
    input logic [47:0] x,
    output logic [5:0] y
);
    logic [11:0][2:0] p;
    logic [5:0][3:0] q;
    logic [2:0][4:0] r;
    always_comb begin
        for (int i = 0; i < 12; i++) p[i] = x[4*i] + x[4*i+1] + x[4*i+2] + x[4*i+3];
        for (int i = 0; i < 6; i++) q[i] = p[2*i] + p[2*i+1];
        for (int i = 0; i < 3; i++) r[i] = q[2*i] + q[2*i+1];
        y = r[0] + r[1] + r[2];
    end
endmodule
